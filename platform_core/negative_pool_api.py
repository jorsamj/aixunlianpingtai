"""Routes use the host application's existing project/session authorization."""
import sqlite3
from typing import Literal
from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from .negative_pool import (
    CategoryRevisionConflict, NegativePool, open_negative_pool,
    MemberOperationConflict, MemberOperationScopeError, NegativePoolAnnotationConflict,
)
from .algorithm_repository import open_algorithm_repository


def create_negative_pool_router(material_store, get_project, public_material, usage_for_page=None, category_actor=None):
    router = APIRouter(prefix='/api/v61/projects/{project_id}/negative-pool')

    def pool(project_id):
        get_project(project_id)
        return open_negative_pool(material_store(project_id))

    def algorithm_scope(project_id, algorithm_id):
        if not algorithm_id:
            return ''  # Legacy project-wide associations remain unconfirmed.
        store = material_store(project_id)
        path = store.project_path / 'algorithms.json'
        identity = str(algorithm_id).strip()
        # Existence is decided by the authoritative provider, not by which
        # SQLite file happens to be on disk: after a cutover the answer lives in
        # PostgreSQL, and a missing file must not be reported as "not found"
        # when the project simply uses the other provider.
        try:
            repository = open_algorithm_repository(path)
            if not repository.exists(identity):
                raise ValueError('algorithm not found')
        except ValueError:
            raise
        except Exception as error:
            raise ValueError('algorithm not found') from error
        return identity

    def invoke(call):
        try:
            return call()
        except CategoryRevisionConflict as error:
            return JSONResponse(status_code=409, content={
                'ok': False, 'code': 'CATEGORY_REVISION_CHANGED',
                'message': '分类已变化，请刷新后重新确认',
                'detail': str(error),
            })
        except MemberOperationConflict as error:
            raise HTTPException(409, str(error)) from error
        except MemberOperationScopeError as error:
            raise HTTPException(404, str(error)) from error
        except NegativePoolAnnotationConflict as error:
            raise HTTPException(409, {
                'code': error.code,
                'message': str(error),
                'count': error.count,
                'image_ids': error.material_ids[:50],
                'annotation_versions': error.versions,
            }) from error
        except (ValueError, sqlite3.IntegrityError) as error:
            raise HTTPException(400, str(error)) from error

    def filters(algorithm_id: str = '', query='', category_id: list[str] = Query(default=[]), label: list[str] = Query(default=[]), joined_days: int | None = None, joined_from: str | None = None, joined_to: str | None = None, review_status: str | None = None, uncategorized: bool = False):
        return dict(algorithm_id=algorithm_id,query=query,category_ids=category_id,labels=label,joined_days=joined_days,joined_from=joined_from,joined_to=joined_to,review_status=review_status,uncategorized=uncategorized)

    from fastapi import Depends

    @router.get('')
    def listing(project_id: str, page: int = 1, page_size: int = 50, target_label: list[str] = Query(default=[]), selected: dict = Depends(filters), reader_view: bool = False, membership_scope: Literal['project', 'algorithm'] = 'project'):
        get_project(project_id)
        if reader_view and page_size > 120:
            raise HTTPException(400, 'reader view page_size must not exceed 120')
        store = material_store(project_id)
        from .annotation_repository import AnnotationRepository
        annotations = AnnotationRepository(store.project_path)
        pool_owner = pool(project_id)
        revisions = (store.current_revision(), annotations.current_revision(), pool_owner.revision())
        # Existing callers can still supply an algorithm id as display metadata.
        # The algorithm workbench opts into filtering by stored membership.
        if membership_scope == 'algorithm':
            if not selected['algorithm_id']:
                raise HTTPException(400, 'algorithm membership scope requires algorithm_id')
            invoke(lambda: algorithm_scope(project_id, selected['algorithm_id']))
        result = invoke(lambda: pool_owner.query(page=page, page_size=page_size,
                                                algorithm_membership=membership_scope == 'algorithm', **selected))
        result['effective_label_codes'] = []
        result['scope_kind'] = membership_scope
        if result['items']:
            # Bounded page projection from the formal GT owner. It marks legacy
            # members whose current annotation was never transferred; those do
            # not qualify as legal background negatives and must be converted
            # through the explicit transfer operation.
            truth = annotations.get_many([row['id'] for row in result['items']])
            for row in result['items']:
                record = truth.get(row['id']) or {}
                boxes = list(record.get('boxes') or [])
                row['negative_pool'].update({
                    'annotation_state': str(record.get('annotation_state') or 'unannotated'),
                    'has_target_boxes': bool(boxes),
                    'target_box_count': len(boxes),
                    'requires_annotation_transfer': bool(boxes) or str(record.get('annotation_state') or '') == 'annotated',
                })
        if usage_for_page and result['items']:
            usage = usage_for_page(project_id, result['items'])
            for row in result['items']:
                row['negative_pool']['training_usage'] = usage.get(row['id'], 'unknown')
        if reader_view:
            from .material_reader_views import material_display
            from .model_asset_views import fields
            def display(row):
                source = row['negative_pool']
                negative = fields(source, ('joined_at', 'review_status', 'algorithm_id', 'qualification',
                    'training_usage', 'annotation_state', 'has_target_boxes', 'target_box_count',
                    'requires_annotation_transfer'))
                negative['categories'] = [fields(category, ('id', 'name', 'enabled')) for category in source.get('categories', [])]
                usage = source.get('training_usage', 'unknown')
                negative['training_usage'] = fields(usage, ('state', 'current_algorithm_trained', 'other_algorithm_trained')) if isinstance(usage, dict) else usage
                return {**material_display(project_id, row), 'negative_pool':negative}
            result['items'] = [display(row) for row in result['items']]
        else:
            result['items']=[{**public_material(project_id,row),'negative_pool':row['negative_pool']} for row in result['items']]
        if revisions != (store.current_revision(), annotations.current_revision(), pool_owner.revision()):
            raise HTTPException(409, 'material, annotation or pool changed; refresh before retry')
        result.update(project_id=project_id, material_revision=revisions[0], annotation_revision=revisions[1], negative_pool_revision=revisions[2])
        return result

    @router.get('/ids')
    def identities(project_id: str, selected: dict = Depends(filters)):
        get_project(project_id)
        invoke(lambda: algorithm_scope(project_id, selected.get('algorithm_id')))
        return invoke(lambda: pool(project_id).query(ids_only=True,**selected))

    @router.get('/categories')
    def categories(project_id: str, query: str = ''):
        owner = pool(project_id)
        revision = owner.revision()
        items = invoke(lambda: owner.categories(query))
        if revision != owner.revision():
            raise HTTPException(409, 'negative pool changed; refresh categories')
        return {'items': items, 'category_revision': revision,
                'category_operations_supported': isinstance(owner, NegativePool) and category_actor is not None}

    def verified_category_actor(request, project_id, owner):
        if category_actor is None:
            raise HTTPException(401, 'category operation requires a verified browser session')
        if not isinstance(owner, NegativePool):
            raise HTTPException(501, 'category operation receipts are unavailable for the active material owner')
        return category_actor(request, project_id)

    def category_write(request, project_id, body, category_id=None, delete=False):
        owner = pool(project_id)
        options = {'name': body.get('name'), 'enabled': body.get('enabled') if category_id else None, 'delete': delete}
        if 'operation_id' in body or 'expected_revision' in body:
            if body.get('operation_id') is None or body.get('expected_revision') is None:
                raise HTTPException(400, 'category operation requires paired revision/id')
            options.update(operation_id=body['operation_id'], expected_revision=body['expected_revision'], project_id=project_id,
                           actor=verified_category_actor(request, project_id, owner))
        return invoke(lambda: owner.category(category_id, **options))

    @router.post('/categories')
    def create(project_id: str, request: Request, body: dict = Body(...)):
        return category_write(request, project_id, body)

    @router.patch('/categories/{category_id}')
    def edit(project_id: str, category_id: str, request: Request, body: dict = Body(...)):
        return category_write(request, project_id, body, category_id)

    @router.get('/category-operations/{operation_id}')
    def category_operation(project_id: str, operation_id: str, request: Request):
        owner = pool(project_id)
        actor = verified_category_actor(request, project_id, owner)
        return invoke(lambda: owner.category_operation(operation_id, actor=actor, project_id=project_id))

    @router.delete('/categories/{category_id}')
    def delete(project_id: str, category_id: str):
        return invoke(lambda: pool(project_id).category(category_id,delete=True))

    @router.post('/members')
    def members(project_id: str, body: dict = Body(...)):
        if 'categories_only' in body and ('expected_revision' not in body or 'operation_id' not in body):
            raise HTTPException(400, 'category membership requires paired revision/id')
        if ('expected_revision' in body or 'operation_id' in body) and (body.get('expected_revision') is None or body.get('operation_id') is None):
            raise HTTPException(400, 'member operation requires paired revision/id')
        return invoke(lambda: pool(project_id).members(body.get('image_ids',[]),action=body.get('action','add'),category_ids=body.get('category_ids',[]),categories_only=body.get('categories_only',False),algorithm_id=algorithm_scope(project_id,body.get('algorithm_id')),report_counts=body.get('report_counts',False),require_empty_gt=body.get('require_empty_gt',False),expected_revision=body.get('expected_revision'),operation_id=body.get('operation_id'),project_id=project_id,operation_kind=body.get('operation_kind'),clear_annotations=body.get('clear_annotations',False),annotation_versions=body.get('annotation_versions')))

    @router.post('/members/preflight')
    def member_preflight(project_id: str, body: dict = Body(...)):
        """Read-only conflict/version preflight for an explicit pool transfer."""
        return invoke(lambda: pool(project_id).annotation_conflicts(body.get('image_ids', [])))

    def confirmed_pool_owner(request, project_id):
        owner = pool(project_id)
        if category_actor is None:
            raise HTTPException(401, 'pool confirmation requires a verified browser session')
        if not isinstance(owner, NegativePool):
            raise HTTPException(501, 'pool confirmation is unavailable for the active material owner')
        return owner, category_actor(request, project_id)

    @router.post('/members/filtered-removal/preview')
    def filtered_removal_preview(project_id: str, request: Request, body: dict = Body(...)):
        owner, actor = confirmed_pool_owner(request, project_id)
        return invoke(lambda: owner.preview_filtered_removal(body.get('filters'), body.get('excluded_image_ids', []),
            revisions=body.get('revisions'), project_id=project_id, actor=actor))

    def run_filtered_removal(project_id, request, body, *, confirm):
        owner, actor = confirmed_pool_owner(request, project_id)
        return invoke(lambda: owner.filtered_removal(body.get('plan_id'), body.get('confirmation_credential'),
            body.get('selection_digest'), project_id=project_id, actor=actor, confirm=confirm))

    @router.post('/members/filtered-removal/confirm')
    def filtered_removal_confirm(project_id: str, request: Request, body: dict = Body(...)):
        if body.get('confirmed') is not True:
            raise HTTPException(422, 'confirm the exact frozen pool selection')
        return run_filtered_removal(project_id, request, body, confirm=True)

    @router.post('/members/filtered-removal/status')
    def filtered_removal_status(project_id: str, request: Request, body: dict = Body(...)):
        return run_filtered_removal(project_id, request, body, confirm=False)

    @router.post('/annotations/restore-pending/preflight')
    def annotation_restore_preflight(project_id: str, request: Request, body: dict = Body(...)):
        owner, _ = confirmed_pool_owner(request, project_id)
        return invoke(lambda: owner.restore_pending_annotations(body.get('image_ids'), body.get('expected_revision')))

    @router.post('/annotations/filtered-restore/preview')
    def filtered_restore_preview(project_id: str, request: Request, body: dict = Body(...)):
        owner, actor = confirmed_pool_owner(request, project_id)
        return invoke(lambda: owner.preview_filtered_restore(body.get('filters'), body.get('excluded_image_ids', []),
            revisions=body.get('revisions'), project_id=project_id, actor=actor))

    def run_filtered_restore(project_id, request, body, *, confirm):
        owner, actor = confirmed_pool_owner(request, project_id)
        return invoke(lambda: owner.filtered_restore(body.get('plan_id'), body.get('confirmation_credential'),
            body.get('selection_digest'), project_id=project_id, actor=actor, confirm=confirm))

    @router.post('/annotations/filtered-restore/confirm')
    def filtered_restore_confirm(project_id: str, request: Request, body: dict = Body(...)):
        if body.get('confirmed') is not True:
            raise HTTPException(422, 'confirm the exact frozen formal annotation versions')
        return run_filtered_restore(project_id, request, body, confirm=True)

    @router.post('/annotations/filtered-restore/status')
    def filtered_restore_status(project_id: str, request: Request, body: dict = Body(...)):
        return run_filtered_restore(project_id, request, body, confirm=False)

    @router.post('/annotations/restore-pending')
    def annotation_restore_commit(project_id: str, request: Request, body: dict = Body(...)):
        owner, actor = confirmed_pool_owner(request, project_id)
        items = body.get('items')
        if body.get('confirmed') is not True or not isinstance(items, list) or not 1 <= len(items) <= 200:
            raise HTTPException(422, 'confirm the formal annotation versions returned by preflight')
        return invoke(lambda: owner.restore_pending_annotations(body.get('image_ids'), body.get('expected_revision'),
            items=items, operation_id=body.get('operation_id'), actor=actor))

    @router.post('/annotations/restore-pending/status')
    def annotation_restore_status(project_id: str, request: Request, body: dict = Body(...)):
        owner, _ = confirmed_pool_owner(request, project_id)
        return invoke(lambda: {'items': owner.pending_annotation_readback(body.get('image_ids'))})

    @router.post('/members/readback')
    def member_readback(project_id: str, body: dict = Body(...)):
        """Read explicit members at the exact public pool revision."""
        ids = body.get('image_ids')
        revision = body.get('expected_revision')
        if (
            not isinstance(ids, list) or not 1 <= len(ids) <= 200
            or any(not isinstance(value, str) or not value or len(value) > 256 for value in ids)
            or len(set(ids)) != len(ids)
            or not isinstance(revision, str) or not revision.isdecimal()
        ):
            raise HTTPException(422, 'invalid member readback scope')
        owner = pool(project_id)
        if owner.revision() != revision:
            raise HTTPException(409, 'negative pool revision changed before readback')
        items = []
        for image_id in ids:
            snapshot = owner.member_snapshot(image_id)
            items.append({
                'image_id': image_id,
                'is_member': snapshot['member'] is not None,
                'category_ids': sorted(snapshot['categories']),
            })
        if owner.revision() != revision:
            raise HTTPException(409, 'negative pool revision changed during readback')
        return {'project_id': project_id, 'negative_pool_revision': revision, 'items': items}

    @router.get('/operations/{operation_id}')
    def member_operation(project_id: str, operation_id: str, algorithm_id: str = '', operation_kind: str = ''):
        get_project(project_id)
        if (not algorithm_id and operation_kind != 'negative_pool.members.v2') or (algorithm_id and operation_kind not in ('','negative_pool.members.v1')):
            raise HTTPException(400, 'member operation scope is required')
        scope = invoke(lambda: algorithm_scope(project_id, algorithm_id))
        result = invoke(lambda: pool(project_id).member_operation(operation_id, algorithm_id=scope, project_id=project_id))
        if result is None:
            raise HTTPException(404, 'member operation receipt not found')
        return result

    @router.post('/upload-intent')
    def upload_intent(project_id: str, body: dict = Body(...)):
        """Post-upload positive intent or negative category association, not GT."""
        project = get_project(project_id)
        kind = str(body.get('sample_type') or '').strip()
        ids = body.get('image_ids', [])
        codes = body.get('label_codes') or []
        categories = body.get('category_ids') or []
        if kind == 'positive':
            if categories:
                raise HTTPException(422, 'positive samples use target labels, not negative categories')
            labels = project.get('labels') or []
            metadata = project.get('label_meta') or []
            allowed = {str(label.get('code') if isinstance(label, dict) else label)
                for index, label in enumerate(labels)
                if (index >= len(metadata) or not isinstance(metadata[index], dict)
                    or (str(metadata[index].get('status') or 'active').lower() == 'active'
                        and metadata[index].get('active') is not False))}
            # Ordinary images may be confirmed without preselecting a target:
            # empty label_codes is "material pending annotation", never GT.
            if not isinstance(codes, list) or any(str(code) not in allowed for code in codes):
                raise HTTPException(422, 'unknown or inactive project label')
            return invoke(lambda: pool(project_id).set_positive_upload_intent(ids, codes))
        if kind == 'negative':
            if codes:
                raise HTTPException(422, 'negative samples use pool categories, not target labels')
            # Categories are optional management metadata. Uploaded negatives are
            # not bound to an algorithm and never write a negative detection class.
            return invoke(lambda: pool(project_id).members(ids, action='add', category_ids=categories,
                clear_annotations=body.get('clear_annotations', False),
                annotation_versions=body.get('annotation_versions')))
        raise HTTPException(422, 'select positive or negative sample type')

    @router.post('/categories/assign')
    def assign(project_id: str, body: dict = Body(...)):
        return invoke(lambda: pool(project_id).members(body.get('image_ids',[]),action=body.get('action','add'),category_ids=body.get('category_ids',[]),categories_only=True))

    return router
