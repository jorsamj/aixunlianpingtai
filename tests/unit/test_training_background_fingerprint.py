"""The explicit batch-confirmation fingerprint must stay byte-identical and bounded.

The creation admission attests "this exact person confirmed these exact source and
GT rows". That digest is consumed by the durable preparation phase, so a change
to the read pattern must not change what is attested. These tests pin both: the
bytes (against the original per-500-row algorithm) and the bounded read behaviour
(a frozen 20k/30k selection must not become one unbounded ``IN`` list).
"""
from __future__ import annotations

import hashlib
import json

from platform_core.annotation_repository import open_annotation_repository
from platform_core.material_repository import (
    MATERIAL_READ_CHUNK,
    MaterialRepository,
    open_material_repository,
)
from platform_core.training_label_tasks import training_background_selection_fingerprint


def _seed(project, count: int, *, with_gt: bool = True) -> list[str]:
    materials = open_material_repository(project)
    ids = [f"img{index:05d}" for index in range(count)]
    materials.upsert_many([
        {
            "id": image_id,
            "filename": f"{image_id}.jpg",
            "object_key": f"uploads/{image_id}.jpg",
            "content_sha256": hashlib.sha256(image_id.encode()).hexdigest(),
            "annotation_state": "annotated" if with_gt else "unannotated",
            "labels": ["fire"] if with_gt else [],
            "created_at": "2026-12-09T00:00:00+00:00",
        }
        for image_id in ids
    ])
    if with_gt:
        annotations = open_annotation_repository(project)
        for offset in range(0, len(ids), 500):
            annotations.upsert_many([
                {
                    "image_id": image_id,
                    "annotation_state": "annotated",
                    "annotation_scope": ["fire"],
                    "boxes": [{"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 60, "y2": 60}],
                    "class_ids": [0],
                    "labels": ["fire"],
                }
                for image_id in ids[offset:offset + 500]
            ])
    return ids


def _reference_fingerprint(project, image_ids: list[str]) -> str:
    """The original algorithm, kept here as the equivalence oracle."""
    from platform_core.annotation_repository import open_annotation_repository as open_gt

    materials = open_material_repository(project)
    annotations = open_gt(project)
    selected = sorted({str(value).strip() for value in image_ids if str(value).strip()})
    fingerprint = hashlib.sha256(b"training-background-selection-v2\n")
    for offset in range(0, len(selected), 500):
        chunk = selected[offset:offset + 500]
        by_id = {str(row.get("id") or ""): row for row in materials.get_many(chunk)}
        gt_by_id = annotations.get_many(chunk)
        for image_id in chunk:
            row = by_id.get(image_id) or {}
            gt = gt_by_id.get(image_id) or {}
            identity = (image_id, bool(row), row, gt.get("version"), annotations.record_digest(gt))
            fingerprint.update(json.dumps(
                identity, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), default=str,
            ).encode("utf-8"))
            fingerprint.update(b"\n")
    return fingerprint.hexdigest()


def test_fingerprint_matches_the_original_algorithm_with_formal_ground_truth(tmp_path):
    ids = _seed(tmp_path, 60)
    assert training_background_selection_fingerprint(tmp_path, ids) == _reference_fingerprint(tmp_path, ids)


def test_fingerprint_keeps_missing_material_and_empty_scope_semantics(tmp_path):
    ids = _seed(tmp_path, 12, with_gt=False)
    selected = [*ids, "img_missing_from_index"]
    assert training_background_selection_fingerprint(tmp_path, selected) == _reference_fingerprint(tmp_path, selected)


def test_fingerprint_reads_one_bounded_material_connection(tmp_path, monkeypatch):
    """A selection beyond the SQLite bound-parameter ceiling must be chunked."""
    ids = _seed(tmp_path, 1200)
    open_material_repository(tmp_path)  # warm the repository before counting
    connections: list[int] = []
    original = MaterialRepository._connect

    def counting(self):
        connections.append(1)
        return original(self)

    monkeypatch.setattr(MaterialRepository, "_connect", counting)
    chunks: list[list[str]] = []
    original_consume = MaterialRepository.consume_many

    def observed(self, image_ids, consume, *, chunk_size=MATERIAL_READ_CHUNK):
        def record(chunk, by_id):
            chunks.append(list(chunk))
            consume(chunk, by_id)

        return original_consume(self, image_ids, record, chunk_size=chunk_size)

    monkeypatch.setattr(MaterialRepository, "consume_many", observed)
    value = training_background_selection_fingerprint(tmp_path, ids)
    # 1200 ids is above the classic 999-parameter ceiling; every statement stays
    # inside the bounded chunk and the whole read uses a single connection.
    assert len(connections) == 1
    assert [len(chunk) for chunk in chunks] == [MATERIAL_READ_CHUNK] * 3
    assert all(len(chunk) <= MATERIAL_READ_CHUNK for chunk in chunks)
    assert sum(len(chunk) for chunk in chunks) == len(ids)
    monkeypatch.undo()
    assert value == _reference_fingerprint(tmp_path, ids)
