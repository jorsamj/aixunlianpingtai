import hashlib
import io
import asyncio
import copy
import threading
import uuid
from pathlib import Path

from PIL import Image


def _png_bytes(index: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (96, 72), (index % 255, 80, 160)).save(output, format="PNG")
    return output.getvalue()


def test_plain_upload_image_decode_and_batch_commit_never_run_on_event_loop(client, monkeypatch):
    import app as app_module

    project_id = client.post(
        "/api/projects", json={"name": "plain-upload-offloop", "labels": []}
    ).json()["id"]
    original_add = app_module.add_image_record
    original_end = app_module._v50_end_image_batch
    original_manifest = app_module._plain_upload_manifest_sync
    worker_threads = []
    manifest_threads = []

    def assert_no_running_event_loop():
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        raise AssertionError("synchronous image upload is blocking the ASGI event loop")

    def checked_add(*args, **kwargs):
        assert_no_running_event_loop()
        worker_threads.append(threading.get_ident())
        return original_add(*args, **kwargs)

    def checked_commit(*args, **kwargs):
        assert_no_running_event_loop()
        worker_threads.append(threading.get_ident())
        return original_end(*args, **kwargs)

    def checked_manifest(*args, **kwargs):
        assert_no_running_event_loop()
        manifest_threads.append(threading.get_ident())
        return original_manifest(*args, **kwargs)

    monkeypatch.setattr(app_module, "add_image_record", checked_add)
    monkeypatch.setattr(app_module, "_v50_end_image_batch", checked_commit)
    monkeypatch.setattr(app_module, "_plain_upload_manifest_sync", checked_manifest)
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (f"image-{i}.png", _png_bytes(i), "image/png")) for i in range(3)],
        data={"upload_request_id": "offloop-manifest-and-commit"},
    )
    response.raise_for_status()
    assert response.json()["uploaded_count"] == 3
    assert len(worker_threads) == 4
    assert len(set(worker_threads)) == 1
    assert len(manifest_threads) == 1


def test_plain_multi_image_upload_uses_batched_sqlite_truth(client, monkeypatch):
    import app as app_module
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.material_repository import MaterialRepository

    project_id = client.post(
        "/api/projects", json={"name": "plain-upload-batch", "labels": []}
    ).json()["id"]

    original_storage_manager = app_module.storage_manager
    storage_manager_calls = 0
    original_add_image_record = app_module.add_image_record
    direct_stream_sources = []

    def tracked_add_image_record(project_id, source, *args, **kwargs):
        direct_stream_sources.append(not isinstance(source, (str, Path)))
        return original_add_image_record(project_id, source, *args, **kwargs)

    monkeypatch.setattr(app_module, "add_image_record", tracked_add_image_record)

    def counted_storage_manager(project):
        nonlocal storage_manager_calls
        storage_manager_calls += 1
        return original_storage_manager(project)

    monkeypatch.setattr(app_module, "storage_manager", counted_storage_manager)

    def unexpected_material_upsert(_self, _record):
        raise AssertionError("plain multi-image upload must not commit materials one image at a time")

    def unexpected_annotation_upsert(_self, *args, **kwargs):
        raise AssertionError("new-image annotations must be committed with upsert_many")

    def unexpected_source_rehash(_path):
        raise AssertionError("multipart receive hash must be reused by add_image_record")

    monkeypatch.setattr(MaterialRepository, "upsert", unexpected_material_upsert)
    monkeypatch.setattr(AnnotationRepository, "upsert", unexpected_annotation_upsert)
    monkeypatch.setattr(app_module, "sha256_file", unexpected_source_rehash)

    payloads = [_png_bytes(index) for index in range(12)]
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[
            ("files", (f"image-{index}.png", payload, "image/png"))
            for index, payload in enumerate(payloads)
        ],
        data={"dataset_id": "default"},
    )
    response.raise_for_status()
    body = response.json()
    assert body["uploaded_count"] == 12, body
    assert body["failed_count"] == 0
    assert storage_manager_calls == 1
    assert direct_stream_sources == [True] * 12
    assert all(item.get("annotation_summary_at") for item in body["uploaded"])
    assert all(item.get("annotation_state") == "unannotated" for item in body["uploaded"])

    materials = MaterialRepository(app_module.project_dir(project_id))
    rows = materials.read().rows
    assert len(rows) == 12
    # One bounded Material identity batch plus one bounded, version-fenced
    # Annotation projection batch; never one transaction per image.
    assert materials.current_revision() == 2
    expected_hashes = {hashlib.sha256(payload).hexdigest() for payload in payloads}
    assert {row["content_sha256"] for row in rows} == expected_hashes

    annotations = AnnotationRepository(app_module.project_dir(project_id)).summary()
    assert annotations["unannotated"] == 12
    assert annotations["total"] == 12


def test_plain_upload_keeps_per_file_failure_isolation(client):
    project_id = client.post(
        "/api/projects", json={"name": "plain-upload-partial", "labels": []}
    ).json()["id"]
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[
            ("files", ("good.png", _png_bytes(1), "image/png")),
            ("files", ("bad.txt", b"not-an-image", "text/plain")),
            ("files", ("also-good.png", _png_bytes(2), "image/png")),
        ],
        data={"dataset_id": "default"},
    )
    response.raise_for_status()
    body = response.json()
    assert body["uploaded_count"] == 2
    assert body["failed_count"] == 1
    assert body["failed"][0]["name"] == "bad.txt"


def test_plain_upload_request_id_replays_without_duplicate_materials(client):
    import app as app_module
    project_id = client.post("/api/projects", json={"name": "plain-upload-idempotent", "labels": []}).json()["id"]
    request_id = "upload-replay-001"
    payloads = [_png_bytes(21), _png_bytes(22)]
    def send():
        return client.post(
            f"/api/projects/{project_id}/images",
            files=[("files", (f"image-{index}.png", payload, "image/png")) for index, payload in enumerate(payloads)],
            data={"dataset_id": "default", "storage_source_id": "default_local", "upload_request_id": request_id},
        )
    first = send(); first.raise_for_status(); first_body = first.json()
    assert first_body["replayed"] is False
    assert first_body["uploaded_count"] == 2
    second = send(); second.raise_for_status(); second_body = second.json()
    assert second_body["replayed"] is True
    assert second_body["uploaded_image_ids"] == first_body["uploaded_image_ids"]
    assert app_module.material_store(project_id).count() == 2
    receipt = client.get(f"/api/v55/projects/{project_id}/upload-batches/{request_id}")
    receipt.raise_for_status(); receipt_body = receipt.json()
    assert receipt_body["upload_request_status"] == "SUCCEEDED"
    assert [item["image"]["id"] for item in receipt_body["items"]] == first_body["uploaded_image_ids"]


def test_plain_upload_request_id_rejects_manifest_reuse_and_preserves_partial_failure(client):
    import app as app_module
    project_id = client.post("/api/projects", json={"name": "plain-upload-manifest-fence", "labels": []}).json()["id"]
    request_id = "upload-replay-002"
    first = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("good.png", _png_bytes(31), "image/png")), ("files", ("bad.txt", b"not-an-image", "text/plain"))],
        data={"dataset_id": "default", "upload_request_id": request_id},
    )
    first.raise_for_status(); body = first.json()
    assert body["uploaded_count"] == 1
    assert body["failed_count"] == 1
    replay = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("good.png", _png_bytes(31), "image/png")), ("files", ("bad.txt", b"not-an-image", "text/plain"))],
        data={"dataset_id": "default", "upload_request_id": request_id},
    )
    replay.raise_for_status()
    assert replay.json()["failed"] == body["failed"]
    assert app_module.material_store(project_id).count() == 1
    conflict = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", ("different.png", _png_bytes(32), "image/png"))],
        data={"dataset_id": "default", "upload_request_id": request_id},
    )
    assert conflict.status_code == 409
    assert "已用于不同文件" in str(conflict.json().get("detail"))
    assert app_module.material_store(project_id).count() == 1


def test_plain_upload_legacy_receipt_without_total_reads_sqlite_store(client, monkeypatch):
    import app as app_module
    from platform_core.material_repository import MaterialRepository

    project_id = client.post(
        "/api/projects", json={"name": "plain-upload-legacy-total", "labels": []}
    ).json()["id"]
    request_id = f"legacy-total-{uuid.uuid4().hex[:10]}"
    payload = _png_bytes(41)

    def send(key):
        return client.post(
            f"/api/projects/{project_id}/images",
            files=[("files", ("legacy-total.png", payload, "image/png"))],
            data={
                "dataset_id": "default", "storage_source_id": "default_local",
                "upload_request_id": key,
            },
        )

    first = send(request_id)
    first.raise_for_status()
    image_id = first.json()["uploaded_image_ids"][0]
    store = app_module.upload_batch_store(project_id)
    receipt = store.read(request_id)
    assert receipt["upload_material_total"] == 1

    legacy_id = f"legacy-no-total-{uuid.uuid4().hex[:8]}"
    legacy = copy.deepcopy(receipt)
    legacy["id"] = legacy_id
    legacy.pop("upload_material_total", None)
    store._write_unlocked(legacy_id, legacy)
    assert "upload_material_total" not in store.read(legacy_id)

    original_count_filtered = MaterialRepository.count_filtered
    calls = []

    def observed_count_filtered(repository, *args, **kwargs):
        calls.append(repository.project_path.name)
        return original_count_filtered(repository, *args, **kwargs)

    monkeypatch.setattr(MaterialRepository, "count_filtered", observed_count_filtered)
    replay = send(legacy_id)
    replay.raise_for_status()
    body = replay.json()
    assert body["replayed"] is True
    assert body["batch_id"] == legacy_id
    assert body["uploaded_image_ids"] == [image_id]
    assert body["uploaded_count"] == 1
    assert body["total"] == 1
    assert calls == [project_id]
