"""The pending-model route keeps the legacy body and bounds paging."""
from __future__ import annotations


def test_pending_models_route_keeps_legacy_shape_and_bounded_paging(client, seeded_project):
    project_id, _ = seeded_project
    endpoint = f"/api/v12/projects/{project_id}/publish/pending"

    legacy = client.get(endpoint)
    assert legacy.status_code == 200
    assert set(legacy.json()) == {"ok", "items"}

    paged = client.get(endpoint, params={"page": 1, "page_size": 10})
    assert paged.status_code == 200, paged.text
    body = paged.json()
    assert body["page"] == 1 and body["page_size"] == 10
    assert isinstance(body["total"], int) and body["total"] >= len(body["items"])
    assert body["has_next"] == (body["total"] > len(body["items"]))

    filtered = client.get(endpoint, params={"page": 1, "page_size": 10, "query": "no-such-model"})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 0

    assert client.get(endpoint, params={"page": 0, "page_size": 10}).status_code == 422
    assert client.get(endpoint, params={"page": 1, "page_size": 501}).status_code == 422
    assert client.get(endpoint, params={"page": 1}).status_code == 422
