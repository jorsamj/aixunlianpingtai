from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import zipfile

from PIL import Image
import pytest


def _image(color):
    raw = BytesIO()
    Image.new("RGB", (64, 48), color).save(raw, "JPEG")
    return raw.getvalue()


def _zip_with_opaque_class_names():
    raw = BytesIO()
    red, blue = _image("red"), _image("blue")
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("dataset/train/images/first.jpg", red)
        archive.writestr("dataset/train/images/second.jpg", blue)
        archive.writestr("dataset/train/labels/first.txt", "0 0.5 0.5 0.4 0.3\n")
        archive.writestr("dataset/train/labels/second.txt", "1 0.2 0.3 0.2 0.25\n")
    return raw.getvalue(), red, blue


def test_signed_zip_reopens_only_the_original_uncommitted_attempt(client, seeded_project, monkeypatch):
    import hashlib
    import time
    from threading import Event

    import app as platform

    project_id, _ = seeded_project
    actor = '["test","first-account"]'
    monkeypatch.setattr(platform, "_project_browser_actor", lambda *_: actor)
    worker = platform.v19_import_worker
    enter, release = Event(), Event()

    def gated_worker(*args):
        enter.set()
        if release.wait(10):
            worker(*args)

    monkeypatch.setattr(platform, "v19_import_worker", gated_worker)
    raw, picture = BytesIO(), _image("seagreen")
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("images/train/recovery.jpg", picture)
    created = client.post(f"/api/v19/projects/{project_id}/datasets/default/import/jobs",
                          data={"folder_confirmation": "true"}, files={"file": ("recovery.zip", raw.getvalue(), "application/zip")})
    assert created.status_code == 200, created.text
    job = created.json()
    url = f"/api/v19/projects/{project_id}/import/jobs/{job['id']}"
    packet = {"source_scan_digest": job["source_scan_digest"], "class_purposes": {}, "group_purposes": {},
              "image_purposes": {}}
    proof = client.post(url + "/impact-preview", json=packet)
    assert proof.status_code == 200, proof.text
    signed = {**packet, "impact_token": proof.json()["impact_token"]}
    first = client.post(url + "/start", json=signed)
    assert first.status_code == 200, first.text
    assert enter.wait(5)
    try:
        assert client.post(url + "/impact-recovery", json={"expected_sequence": first.json()["enqueue_sequence"]}).status_code == 409
        changed = client.post(f"/api/v61/projects/{project_id}/negative-pool/categories", json={"name": "Revision drift"})
        assert changed.status_code in (200, 201), changed.text
    finally:
        release.set()

    def wait_for(predicate):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            current = client.get(url).json()
            if predicate(current):
                return current
            time.sleep(0.03)
        raise AssertionError(current)

    failure = wait_for(lambda current: current.get("impact_recovery_sequence") is not None)
    assert failure["status"] == "failed"
    assert failure["formal_commit_completed"] is False
    checksum = hashlib.sha256(picture).hexdigest()
    assert platform.material_store(project_id).find_existing_content_hashes([checksum]) == set()
    assert client.post(url + "/start", json=signed).status_code == 409
    original = {"expected_sequence": failure["impact_recovery_sequence"]}
    assert client.post(url + "/impact-recovery").status_code == 422
    actor = '["test","other-account"]'
    assert client.post(url + "/impact-recovery", json=original).status_code == 409
    actor = '["test","first-account"]'
    recovered = client.post(url + "/impact-recovery", json=original)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["status"] == "selecting"
    assert recovered.json()["id"] == job["id"]
    assert client.post(url + "/impact-recovery", json=original).status_code == 409
    assert client.post(url + "/start", json=signed).status_code == 409
    preview = client.post(url + "/impact-preview", json=packet)
    assert preview.status_code == 200, preview.text
    assert preview.json()["impact"]["importable_images"] == 1
    enter.clear()
    release.clear()
    second = client.post(url + "/start", json={**packet, "impact_token": preview.json()["impact_token"]})
    assert second.status_code == 200, second.text
    assert enter.wait(5)
    try:
        changed = client.post(f"/api/v61/projects/{project_id}/negative-pool/categories", json={"name": "Second revision drift"})
        assert changed.status_code in (200, 201), changed.text
    finally:
        release.set()
    second_failure = wait_for(lambda current: current.get("impact_recovery_sequence") is not None)
    assert second_failure["impact_recovery_sequence"] > original["expected_sequence"]
    current = {"expected_sequence": second_failure["impact_recovery_sequence"]}
    assert client.post(url + "/impact-recovery", json=original).status_code == 409
    assert client.get(url).json()["impact_recovery_sequence"] == current["expected_sequence"]
    assert client.post(url + "/impact-recovery", json=current).status_code == 200
    proof = client.post(url + "/impact-preview", json=packet)
    retried = client.post(url + "/start", json={**packet, "impact_token": proof.json()["impact_token"]})
    assert retried.status_code == 200, retried.text
    done = wait_for(lambda current: current.get("status") in {"done", "failed"})
    assert done["status"] == "done", done
    assert done["report"]["imported_images"] == 1
    assert platform.material_store(project_id).find_existing_content_hashes([checksum]) == {checksum}
    assert client.post(url + "/impact-recovery", json=current).status_code == 409


def test_zip_label_mapping_can_preview_each_opaque_class_before_material_commit(client, seeded_project):
    import app as platform

    project_id, _seed = seeded_project
    archive, first_image, second_image = _zip_with_opaque_class_names()
    response = client.post(
        f"/api/v19/projects/{project_id}/datasets/default/import/jobs",
        files={"file": ("opaque-labels.zip", archive, "application/zip")},
    )
    assert response.status_code == 200, response.text
    job = response.json()
    assert job["status"] == "selecting"
    assert {row["name"] for row in job["external_classes"]} == {"class_0", "class_1"}
    assert "class_samples" not in job  # bulk image refs never enter polling JSON

    for class_id, expected, expected_x in [
        ("0", first_image, 50.0),
        ("1", second_image, 20.0),
    ]:
        base = f"/api/v19/projects/{project_id}/import/jobs/{job['id']}/classes/{class_id}"
        result = client.get(base + "/samples")
        assert result.status_code == 200, result.text
        samples = result.json()["samples"]
        assert len(samples) == 1
        assert round(samples[0]["bbox"]["cx"] * 100) == expected_x
        assert samples[0]["preview_url"].startswith(base + "/sample-content?")
        preview = client.get(samples[0]["preview_url"])
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("image/jpeg")
        assert preview.content == expected

    assert client.get(
        f"/api/v19/projects/{project_id}/import/jobs/{job['id']}/classes/77/samples"
    ).status_code == 404
    assert not (platform.v19_job_dir(project_id, job["id"]) / "extracted").exists()


def test_zip_pre_import_samples_do_not_guess_when_split_stems_are_ambiguous():
    from platform_core.zip_label_samples import build_zip_class_samples

    raw = BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("train/images/repeat.jpg", b"one")
        archive.writestr("val/images/repeat.jpg", b"two")
        archive.writestr("labels/repeat.txt", "0 0.5 0.5 0.3 0.3\n")
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        evidence = build_zip_class_samples(
            archive,
            [{"path": "train/images/repeat.jpg"}, {"path": "val/images/repeat.jpg"}],
            [{"class_id": "0", "name": "class_0"}],
            "YOLO",
        )
    assert evidence == {}


def test_impact_image_paging_is_bounded_over_a_real_zip_scan(client, seeded_project):
    project_id, _ = seeded_project
    image = _image("cadetblue")
    raw = BytesIO()
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index in range(241):
            archive.writestr(f"images/train/camera-{index:03d}.jpg", image)
    uploaded = client.post(f"/api/v19/projects/{project_id}/datasets/default/import/jobs",
                           data={"folder_confirmation": "true"},
                           files={"file": ("bounded-scan.zip", raw.getvalue(), "application/zip")})
    assert uploaded.status_code == 200, uploaded.text
    job = uploaded.json()
    read = f"/api/v19/projects/{project_id}/import/jobs/{job['id']}/impact-images"
    first = client.get(read, params={"limit": 50}).json()
    last = client.get(read, params={"offset": 240, "limit": 50}).json()
    assert first["total"] == last["total"] == 241
    assert first["scan_digest"] == last["scan_digest"] == job["source_scan_digest"]
    assert len(first["items"]) == 50
    assert [row["path"] for row in last["items"]] == ["images/train/camera-240.jpg"]
    match = client.get(read, params={"query": "CAMERA-240", "limit": 20}).json()
    assert match["total"] == 1 and match["items"] == last["items"]
    assert client.get(read, params={"limit": 51}).status_code == 422


@pytest.mark.skipif(os.environ.get("GITHUB_ACTIONS") != "true", reason="30k scan metadata verification runs on GitHub-hosted CI")
def test_impact_images_queries_30000_saved_rows_without_returning_the_manifest(client, seeded_project):
    from hashlib import sha256
    import json
    from math import ceil
    from time import perf_counter

    import psutil
    import app as platform

    project_id, _ = seeded_project
    archive, red, _ = _zip_with_opaque_class_names()
    upload = client.post(f"/api/v19/projects/{project_id}/datasets/default/import/jobs",
                         data={"folder_confirmation": "true"},
                         files={"file": ("metadata-scan.zip", archive, "application/zip")})
    upload.raise_for_status()
    identity = upload.json()["id"]
    job = platform.v19_read_job(project_id, identity)
    images = platform.v19_read_scan_images(project_id, identity)
    assert len(images) == 2
    original_path = "dataset/train/images/first.jpg"
    original = next(row for row in images if row["path"] == original_path)
    images.extend({**original, "path": f"generated/train/camera-{index:05}.jpg"} for index in range(29998))
    # Only the two original members have ZIP bytes. Synthetic rows measure the
    # persisted manifest read path and are never submitted to the import Worker.
    job["source_scan_digest"] = sha256(json.dumps(images, sort_keys=True).encode()).hexdigest()
    platform.v19_write_scan_images(project_id, identity, images)
    platform.v19_write_job(project_id, job)
    api = f"/api/v19/projects/{project_id}/import/jobs/{identity}"
    process = psutil.Process()
    del images
    rss = process.memory_info().rss
    times = []
    for offset in (0, 29950, 0, 29950, 0, 29950, 0, 29950):
        start = perf_counter()
        response = client.get(api + "/impact-images", params={"offset": offset, "limit": 50})
        times.append((perf_counter() - start) * 1000)
        response.raise_for_status()
        assert len(response.content) < 24 * 1024
        data = response.json()
        assert data["total"] == 30000 and len(data["items"]) == 50
        assert data["scan_digest"] == job["source_scan_digest"]
        if offset:
            assert data["items"][-1]["path"] == "generated/train/camera-29997.jpg"
    filtered = client.get(api + "/impact-images", params={"query": "CAMERA-29997"})
    filtered.raise_for_status()
    assert filtered.json()["total"] == 1
    assert [item["path"] for item in filtered.json()["items"]] == ["generated/train/camera-29997.jpg"]
    image = client.get(api + "/impact-image-content", params={"path": original_path, "scan_digest": job["source_scan_digest"]})
    assert image.status_code == 200 and image.content == red
    warm = sorted(times[1:])
    print(f"ZIP 30k metadata: first={times[0]:.1f} ms, warm median={warm[len(warm)//2]:.1f} ms, "
          f"warm p95={warm[ceil(len(warm)*.95)-1]:.1f} ms, page={len(response.content)} bytes, "
          f"process RSS before={rss}, after={process.memory_info().rss}")


def test_zip_pre_import_samples_are_bounded_to_eight_and_do_not_choose_labels():
    from platform_core.zip_label_samples import build_zip_class_samples

    raw = BytesIO()
    images = []
    with zipfile.ZipFile(raw, "w") as archive:
        for index in range(25):
            path = f"dataset/images/img{index}.jpg"
            images.append({"path": path})
            archive.writestr(path, b"small-image")
            archive.writestr(
                f"dataset/labels/img{index}.txt", "0 0.5 0.5 0.3 0.3\n"
            )
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        evidence = build_zip_class_samples(
            archive, images, [{"class_id": "0", "name": "class_0"}],
            "YOLO", limit=8,
        )
    assert len(evidence["0"]) == 8
    assert all("target_label" not in row and "mapping" not in row for row in evidence["0"])



def test_same_image_preserves_multiple_original_boxes_for_its_class():
    from platform_core.zip_label_samples import build_zip_class_samples

    raw = BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("train/images/people.jpg", _image("white"))
        archive.writestr("train/labels/people.txt",
                         "0 0.2 0.2 0.2 0.2\n0 0.8 0.8 0.1 0.1\n1 0.5 0.5 0.3 0.3\n")
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        samples = build_zip_class_samples(
            archive, [{"path": "train/images/people.jpg"}],
            [{"class_id": "0"}, {"class_id": "1"}], "YOLO")
    assert len(samples["0"]) == 1
    assert [round(box["cx"], 2) for box in samples["0"][0]["bboxes"]] == [0.2, 0.8]
    assert len(samples["1"][0]["bboxes"]) == 1
    assert samples["0"][0]["image_path"] == samples["1"][0]["image_path"]


def test_coco_and_voc_source_boxes_use_original_class_ids_and_dimensions():
    import json
    from platform_core.zip_label_samples import build_zip_class_samples

    raw = BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("data/images/coco.jpg", _image("green"))
        archive.writestr("data/images/voc.jpg", _image("yellow"))
        archive.writestr("data/annotations.json", json.dumps({
            "images": [{"id": 41, "file_name": "coco.jpg", "width": 64, "height": 48}],
            "annotations": [{"image_id": 41, "category_id": 7, "bbox": [8, 12, 16, 24]},
                            {"image_id": 41, "category_id": 7, "bbox": [32, 12, 8, 12]}]
        }))
        archive.writestr("data/Annotations/voc.xml", """<annotation>
            <filename>voc.jpg</filename><size><width>64</width><height>48</height></size>
            <object><name>helmet</name><bndbox>
            <xmin>8</xmin><ymin>12</ymin><xmax>24</xmax><ymax>36</ymax>
            </bndbox></object></annotation>""")
    raw.seek(0)
    images = [{"path": "data/images/coco.jpg"}, {"path": "data/images/voc.jpg"}]
    with zipfile.ZipFile(raw) as archive:
        coco = build_zip_class_samples(archive, images, [{"class_id": "7"}], "COCO")
        voc = build_zip_class_samples(
            archive, images, [{"class_id": "helmet"}], "Pascal VOC",
            normalize_name=lambda value: value.strip().lower())
    assert coco["7"][0]["filename"] == "coco.jpg"
    assert len(coco["7"][0]["bboxes"]) == 2
    assert coco["7"][0]["bbox"] == {"cx": 0.25, "cy": 0.5, "w": 0.25, "h": 0.5}
    assert voc["helmet"][0]["filename"] == "voc.jpg"
    assert voc["helmet"][0]["bbox"] == coco["7"][0]["bbox"]


def test_large_image_inventory_uses_unambiguous_path_pairing():
    from platform_core.zip_label_samples import build_zip_class_samples

    paths = [{"path": f"dataset/train/images/other_{index}.jpg"} for index in range(20_000)]
    paths.extend([{"path": "dataset/train/images/same.jpg"},
                  {"path": "dataset/val/images/same.jpg"}])
    raw = BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("dataset/train/labels/same.txt", "0 0.4 0.5 0.2 0.3\n")
        archive.writestr("dataset/val/labels/same.txt", "1 0.6 0.5 0.2 0.3\n")
    raw.seek(0)
    with zipfile.ZipFile(raw) as archive:
        samples = build_zip_class_samples(archive, paths,
                     [{"class_id": "0"}, {"class_id": "1"}], "YOLO")
    assert samples["0"][0]["image_path"] == "dataset/train/images/same.jpg"
    assert samples["1"][0]["image_path"] == "dataset/val/images/same.jpg"
