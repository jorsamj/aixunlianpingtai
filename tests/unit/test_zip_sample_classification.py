"""v19 scan confirmation freezes upload kind independently from formal GT."""
from platform_core.material_ingestion_service import MaterialIngestionService
import copy
import hashlib
import hmac
import threading
from types import SimpleNamespace

import pytest

from tests.unit.test_negative_pool import setup
from platform_core.material_ingestion_contracts import V19ImportStartReq
from platform_core.storage import zip_folders


def test_new_classless_zip_waits_for_kind_and_freezes_negative_category(tmp_path, monkeypatch):
    import app as api

    repository, pool = setup(tmp_path)
    category = pool.category(name='背光')
    project = {'labels': ['fire', 'retired'], 'label_meta': [{}, {'status': 'disabled'}]}
    job = {'id': 'zip-1', 'dataset_id': 'default', 'status': 'selecting',
           'external_classes': [], 'sample_classification_required': True, 'image_count': 1}
    monkeypatch.setattr(api, 'get_project', lambda _: project)
    monkeypatch.setattr(api, 'material_store', lambda _: repository)
    monkeypatch.setattr(api, 'v19_read_job', lambda *_: copy.deepcopy(job))
    monkeypatch.setattr(api, 'v19_write_job', lambda _, updated, **__: job.update(copy.deepcopy(updated)))
    monkeypatch.setattr(MaterialIngestionService, 'v19_public_job', staticmethod(lambda _, updated: dict(updated)))
    monkeypatch.setattr(api, 'v19_import_jobs_dir', lambda _: tmp_path)
    monkeypatch.setattr(api, 'v19_read_import_report', lambda *_: {'imported_image_ids': []})
    monkeypatch.setattr(threading.Thread, 'start', lambda _: None)

    def start(**body):
        return api._v19_start_import_job_locked('test', 'zip-1', api.V19ImportStartReq(**body))

    with pytest.raises(api.HTTPException) as unclassified:
        start()
    assert unclassified.value.status_code == 422
    with pytest.raises(api.HTTPException) as inactive:
        start(sample_type='positive', intended_label_codes=['retired'])
    assert inactive.value.status_code == 422
    with pytest.raises(api.HTTPException) as absent_category:
        start(sample_type='negative', negative_category_ids=['not-a-category'])
    assert absent_category.value.status_code == 422

    started = start(sample_type='negative', negative_category_ids=[category['id']])
    assert started['upload_sample_type'] == 'negative'
    assert started['upload_negative_category_ids'] == [category['id']]
    assert started['upload_intended_label_codes'] == []
    assert started['status'] == 'running'
    assert pool.query()['total'] == 0, 'scan confirmation must not tag any image before formal import'

    job['status'] = 'failed'
    with pytest.raises(api.HTTPException) as changed:
        start(sample_type='positive', intended_label_codes=['fire'])
    assert changed.value.status_code == 409


def test_signed_zip_impact_rejects_wrong_actor_project_or_expired_confirmation(monkeypatch):
    from fastapi import HTTPException
    from platform_core import material_ingestion_service

    service = MaterialIngestionService(SimpleNamespace())
    revisions = {'material': '5', 'categories': '7', 'labels': 'd' * 64}
    monkeypatch.setattr(service, 'v19_impact_revisions', lambda _project: revisions)
    monkeypatch.setattr(material_ingestion_service.time, 'time', lambda: 1000)
    request = V19ImportStartReq(source_scan_digest='scan-digest', class_purposes={}, image_purposes={})
    plan = {'selected_paths': ['train/example.jpg'], 'image_rules': {'train/example.jpg': {'sample_type': 'negative'}}}
    actor = '["local","auditor"]'
    evidence = {'actor': hashlib.sha256(actor.encode()).hexdigest(), 'project_id': 'p', 'job_id': 'zip',
                'archive_digest': 'zip-sha', 'scan_digest': request.source_scan_digest,
                'intent_digest': zip_folders.digest(request.model_dump(exclude={'impact_token'})),
                'plan_digest': zip_folders.digest(plan), 'revisions': revisions, 'expires_at': 1001}

    def signer(value):
        return hmac.new(b'test-only', zip_folders.digest(value).encode(), hashlib.sha256).hexdigest()

    request.impact_token = signer(evidence)
    job = {'source_zip_sha256': 'zip-sha', 'impact_preview': evidence}
    assert service._v19_verify_impact('p', 'zip', job, request, plan, actor, signer) == evidence
    for project_id, identity in (('other', actor), ('p', '["test","auditor"]')):
        with pytest.raises(HTTPException) as rejected:
            service._v19_verify_impact(project_id, 'zip', job, request, plan, identity, signer)
        assert rejected.value.status_code == 409
    monkeypatch.setattr(material_ingestion_service.time, 'time', lambda: 1002)
    with pytest.raises(HTTPException) as expired:
        service._v19_verify_impact('p', 'zip', job, request, plan, actor, signer)
    assert expired.value.status_code == 409
    job['impact_accepted'] = evidence
    assert service._v19_verify_impact('p', 'zip', job, request, plan, actor, signer) == evidence
