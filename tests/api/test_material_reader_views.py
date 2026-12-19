from types import SimpleNamespace
import json
import app as api

def test_material_reader_projection_is_paged_safe_and_full_detail_is_explicit(monkeypatch):
    row={'id':'image','filename':'photo.jpg','width':640,'height':480,'stored_path':'/private/photo.jpg','object_key':'PRIVATE_KEY','content_sha256':'a'*64,'annotation_preview':[{'x1':1,'y1':2,'x2':50,'y2':60,'label':'smoke'}],'box_count':40}
    store=SimpleNamespace(list_page=lambda **kw:SimpleNamespace(items=[row],total=1,next_cursor=None),get_many=lambda ids:[row],current_revision=lambda:7)
    monkeypatch.setattr(api,'get_project',lambda p:{'id':p});monkeypatch.setattr(api,'material_store',lambda p:store)
    monkeypatch.setattr(api,'read_annotation',lambda p,i:{'boxes':[{'x1':1,'y1':2,'x2':50,'y2':60,'label':'smoke'}]*40,'annotation_state':'annotated','version':9})
    legacy_calls=[]
    original_public_material=api.public_material
    def track_legacy_projection(project_id, image):
        legacy_calls.append(image['id'])
        return original_public_material(project_id, image)
    monkeypatch.setattr(api,'public_material',track_legacy_projection)
    listing=api.list_materials_v61('p',page=1,page_size=24,storage_source_id=None,label=None,reader_view=True)
    assert listing['project_id']=='p' and len(listing['items'])==1 and listing['items'][0]['boxes_preview_only'] is True
    assert 'PRIVATE_KEY' not in json.dumps(listing) and '/private' not in json.dumps(listing)
    assert legacy_calls == []
    legacy=api.list_materials_v61('p',page=1,page_size=24,storage_source_id=None,label=None)
    assert legacy_calls == ['image'] and legacy['items'][0]['id'] == 'image'
    detail=api.get_annotation('p','image',reader_view=True)
    assert detail['boxes_total']==40 and len(detail['annotation']['boxes'])==40 and detail['annotation']['boxes'][0]['x2']==50
    assert detail['boxes_truncated'] is False and detail['annotation']['annotation_version']==9
    assert '/private' not in json.dumps(detail)


def test_legacy_material_delegates_pass_reader_filters_and_projection_parameters(monkeypatch):
    seen = {}

    class FakeService:
        def list_materials_v61(self, **kwargs):
            seen["materials"] = kwargs
            return {"items": []}

        def list_material_ids_v61(self, **kwargs):
            seen["ids"] = kwargs
            return {"items": []}

    monkeypatch.setattr(api, "_material_catalog_service", lambda: FakeService())
    api.list_materials_v61(
        "p", query="smoke", storage_source_id=["source-a"], label=["fire"], annotation_state="confirmed_empty",
        source_batch_id="batch-x", quality_status="processed",
        created_from="2026-01-01", created_to="2026-01-31", reader_view=True,
        sample_kind="negative", dataset_id="ds-fire",
    )
    api.list_material_ids_v61(
        "p", limit=17, query="smoke", storage_source_id=["source-b"], label=["fire"], annotation_state="confirmed_empty",
        source_batch_id="batch-x", quality_status="processed",
        created_from="2026-01-01", created_to="2026-01-31", narrow=True,
        expected_revision=7, sample_kind="positive", dataset_id="ds-fire",
    )
    assert seen["materials"]["sample_kind"] == "negative"
    assert seen["materials"]["source_batch_id"] == "batch-x"
    assert seen["materials"]["quality_status"] == "processed"
    assert seen["materials"]["created_from"] == "2026-01-01"
    assert seen["materials"]["created_to"] == "2026-01-31"
    assert seen["materials"]["reader_view"] is True
    assert seen["materials"]["dataset_id"] == "ds-fire"
    assert seen["materials"]["storage_source_id"] == ["source-a"]
    assert seen["materials"]["label"] == ["fire"]
    assert seen["ids"]["limit"] == 17
    assert seen["ids"]["sample_kind"] == "positive"
    assert seen["ids"]["source_batch_id"] == "batch-x"
    assert seen["ids"]["quality_status"] == "processed"
    assert seen["ids"]["created_from"] == "2026-01-01"
    assert seen["ids"]["created_to"] == "2026-01-31"
    assert seen["ids"]["narrow"] is True
    assert seen["ids"]["expected_revision"] == 7
    assert seen["ids"]["dataset_id"] == "ds-fire"
    assert seen["ids"]["storage_source_id"] == ["source-b"]
    assert seen["ids"]["label"] == ["fire"]


def test_material_ids_compat_entry_uses_plain_defaults_and_preserves_explicit_filters(monkeypatch):
    seen = []

    class FakeMaterials:
        def current_revision(self):
            return 7

        def iter_filtered_ids(self, filters, cursor=None, limit=500, *, include_total=True):
            seen.append((filters, cursor, limit, include_total))
            return SimpleNamespace(items=["id-a"], next_cursor=None, total=1)

    monkeypatch.setattr(api, "get_project", lambda _project_id: {"id": "p"})
    monkeypatch.setattr(api, "material_store", lambda _project_id: FakeMaterials())
    result = api.list_material_ids_v61("p", limit=17, narrow=True)
    assert result == {"items": ["id-a"], "next_cursor": None, "total": 1, "repository_revision": 7}
    filters, cursor, limit, include_total = seen[-1]
    assert filters["storage_source_ids"] == [] and filters["labels"] == []
    assert cursor is None and limit == 17 and include_total is True

    explicit = api.list_material_ids_v61(
        "p", limit=17, query="smoke", storage_source_id=["source-a"], label=["fire"],
        annotation_state="confirmed_empty", narrow=True, expected_revision=7,
    )
    assert explicit["repository_revision"] == 7
    filters, _cursor, _limit, _include_total = seen[-1]
    assert filters["query"] == "smoke"
    assert filters["storage_source_ids"] == ["source-a"]
    assert filters["labels"] == ["fire"]
    assert filters["annotation_state"] == "confirmed_empty"


def test_material_catalog_migration_preserves_original_openapi_surface():
    import re
    import app as application
    expected = [('get', '/api/v61/projects/{project_id}/materials', 'list_materials_v61'), ('get', '/api/v61/projects/{project_id}/materials/ids', 'list_material_ids_v61'), ('get', '/api/v61/projects/{project_id}/materials/status-counts', 'material_status_counts_v61'), ('get', '/api/v61/projects/{project_id}/materials/{image_id}/content', 'material_content_v61'), ('get', '/api/v61/projects/{project_id}/materials/{image_id}/content/thumbnail', 'material_thumbnail_v61'), ('get', '/api/projects/{project_id}/datasets', 'list_datasets'), ('post', '/api/projects/{project_id}/datasets', 'create_dataset'), ('put', '/api/projects/{project_id}/datasets/{dataset_id}', 'update_dataset'), ('get', '/api/projects/{project_id}/images', 'list_images'), ('get', '/api/v12/projects/{project_id}/labels', 'v12_list_labels'), ('get', '/api/v17/projects/{project_id}/datasets/{dataset_id}/quality', 'v17_dataset_quality'), ('get', '/api/v12/projects/{project_id}/datasets/{dataset_id}/summary', 'v12_dataset_summary')]
    schema = application.app.openapi()
    for method, path, name in expected:
        operation = schema["paths"][path][method]
        assert operation["operationId"] == re.sub(r"\W", "_", name + path) + "_" + method
    for method, path in (("post", "/api/projects/{project_id}/datasets"), ("put", "/api/projects/{project_id}/datasets/{dataset_id}")):
        assert schema["paths"][path][method]["requestBody"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/DatasetReq"


def test_material_governance_migration_preserves_original_http_contract():
    import re
    import app as application
    try:
        from fastapi.routing import iter_route_contexts
        route_contexts = list(iter_route_contexts(application.app.routes))
    except ImportError:
        from types import SimpleNamespace
        route_contexts = [SimpleNamespace(path=route.path, original_route=route) for route in application.app.routes if hasattr(route, "path")]
    expected = [('delete', '/api/projects/{project_id}/datasets/{dataset_id}', 'delete_dataset', None), ('delete', '/api/projects/{project_id}/images/{image_id}', 'delete_image', None), ('post', '/api/v46/projects/{project_id}/images/batch-delete', 'v46_batch_delete_images', 'V46BatchDeleteImagesReq'), ('patch', '/api/v12/projects/{project_id}/images/{image_id}', 'v12_patch_image', 'ImagePatchReq'), ('post', '/api/v20/projects/{project_id}/images/batch_split', 'v20_batch_image_split', 'BatchImageSplitReq'), ('post', '/api/v12/projects/{project_id}/datasets/{dataset_id}/auto_split', 'v12_auto_split', 'BatchSplitReq'), ('post', '/api/v52/projects/{project_id}/images/mark-ready', 'v52_mark_ready', 'V52ReadyReq'), ('post', '/api/v49/projects/{project_id}/images/mark-processed', 'v49_mark_processed', 'V46BatchDeleteImagesReq')]
    schema = application.app.openapi()
    for method, path, name, payload in expected:
        operation = schema["paths"][path][method]
        assert operation["operationId"] == re.sub(r"\W", "_", name + path) + "_" + method
        routes = [context for context in route_contexts if context.path == path and method.upper() in getattr(context.original_route, "methods", set())]
        assert len(routes) == 1
        assert routes[0].original_route.endpoint.__module__ == "platform_core.material_governance_api"
        if payload:
            assert operation["requestBody"]["content"]["application/json"]["schema"]["$ref"] == "#/components/schemas/" + payload
