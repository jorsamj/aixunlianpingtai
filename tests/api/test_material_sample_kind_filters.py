import io

from PIL import Image

import app as app_module


def _upload(client, project_id: str, filename: str):
    payload = io.BytesIO()
    Image.new("RGB", (96, 80), "#dbeafe").save(payload, format="JPEG")
    response = client.post(
        f"/api/projects/{project_id}/images",
        files=[("files", (filename, payload.getvalue(), "image/jpeg"))],
        data={"dataset_id": "default"},
    )
    assert response.status_code == 200, response.text
    return response.json()["uploaded"][0]


def _box():
    return {"id": "sample-box", "label": "fire", "x1": 5, "y1": 6, "x2": 60, "y2": 64}


def test_positive_and_negative_tabs_use_formal_ground_truth_only(client, seeded_project):
    project_id, unannotated = seeded_project
    positive = _upload(client, project_id, "formal-positive.jpg")
    negative = _upload(client, project_id, "formal-negative.jpg")
    app_module.write_annotation(project_id, positive["id"], [_box()], "annotated", annotation_scope=["fire"])
    app_module.write_annotation(project_id, negative["id"], [], "confirmed_empty", annotation_scope=["fire"])

    base = f"/api/v61/projects/{project_id}/materials"
    def listing(kind):
        response = client.get(
            base,
            params={"reader_view": "true", "page": "1", "page_size": "24", "sample_kind": kind},
        )
        assert response.status_code == 200, response.text
        return response.json()

    positive_page = listing("positive")
    negative_page = listing("negative")
    assert positive_page["total"] == 1
    assert [item["id"] for item in positive_page["items"]] == [positive["id"]]
    assert negative_page["total"] == 1
    assert [item["id"] for item in negative_page["items"]] == [negative["id"]]
    # An unannotated upload is neither a positive nor a confirmed negative.
    assert unannotated["id"] not in {item["id"] for item in positive_page["items"] + negative_page["items"]}

    positive_ids = client.get(
        base + "/ids",
        params={"sample_kind": "positive", "narrow": "true", "limit": "10"},
    )
    negative_ids = client.get(
        base + "/ids",
        params={"sample_kind": "negative", "narrow": "true", "limit": "10"},
    )
    assert positive_ids.status_code == 200, positive_ids.text
    assert negative_ids.status_code == 200, negative_ids.text
    assert positive_ids.json()["items"] == [positive["id"]]
    assert negative_ids.json()["items"] == [negative["id"]]

    positive_counts = client.get(base + "/annotation-counts", params={"sample_kind": "positive"})
    negative_counts = client.get(base + "/annotation-counts", params={"sample_kind": "negative"})
    assert positive_counts.status_code == 200, positive_counts.text
    assert negative_counts.status_code == 200, negative_counts.text
    assert positive_counts.json()["total"] == 1
    assert positive_counts.json()["annotated"] == 1
    assert negative_counts.json()["total"] == 1
    assert negative_counts.json()["confirmed_empty"] == 1

    frozen = client.post(
        f"/api/v60/projects/{project_id}/annotation-selections",
        json={"query": "", "labels": [], "annotation_state": None, "sample_kind": "positive",
              "image_ids": [], "excluded_image_ids": []},
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["count"] == 1

    invalid = client.get(base, params={"sample_kind": "all"})
    assert invalid.status_code == 422
