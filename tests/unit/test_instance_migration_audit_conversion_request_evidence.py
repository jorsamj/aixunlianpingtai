from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from instance_migration_fixture import default_instance  # noqa: E402
from platform_core.instance_migration_audit import (  # noqa: E402
    run_compare, run_inventory_or_preflight, run_path_check,
)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def codes(out: Path) -> set[str]:
    return {row["code"] for row in read_jsonl(out / "findings.jsonl")}


def evidence_record(project_id: str, request_id: str, kind: str) -> tuple[str, dict]:
    job_id = hashlib.sha256(f"conversion\x00{project_id}\x00{request_id}".encode("utf-8")).hexdigest()[:24]
    schema = ("conversion-request-registration-v1" if kind == "request-registrations"
              else "conversion-request-closure-v1")
    stamp = "registered_at" if kind == "request-registrations" else "closed_at"
    return job_id, {
        "schema": schema, "project_id": project_id, "request_id": request_id,
        "job_id": job_id, "request_identity": "a" * 64,
        "source_id": "version::a::v", "target": "onnx", "resource_id": "local",
        "actor_id": '["local","alice"]', stamp: "2027-01-02T00:00:00",
    }


def write_evidence(root: Path, kind: str, request_id: str, *, mutate=None) -> Path:
    job_id, record = evidence_record("p1", request_id, kind)
    if mutate:
        record = mutate(record)
    path = root / "projects" / "p1" / "deployment" / kind / f"{job_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return path


def test_conversion_request_evidence_inventory_and_compare_missing_or_changed(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    default_instance(source)
    # Old instances without these directories remain valid (no false failure).
    old_out = tmp_path / "old-out"
    assert run_inventory_or_preflight(source, old_out).exit_code == 0
    assert not (source / "projects" / "p1" / "deployment" / "request-registrations").exists()

    write_evidence(source, "request-registrations", "conv_request_00001")
    write_evidence(source, "request-closures", "conv_request_00002")
    source_out = tmp_path / "source-out"
    assert run_inventory_or_preflight(source, source_out).exit_code == 0, read_jsonl(source_out / "findings.jsonl")
    assets = read_jsonl(source_out / "assets.jsonl")
    kinds = {row["kind"] for row in assets}
    assert "conversion_request_registration" in kinds
    assert "conversion_request_closure" in kinds
    # Actor plaintext must not be emitted in the manifest identity.
    serialized = (source_out / "assets.jsonl").read_text(encoding="utf-8")
    assert '["local","alice"]' not in serialized

    target = tmp_path / "target"
    target.mkdir()
    default_instance(target)
    write_evidence(target, "request-registrations", "conv_request_00001")
    # closure missing on target
    target_out = tmp_path / "target-out"
    assert run_inventory_or_preflight(target, target_out).exit_code == 0
    compare_missing = tmp_path / "compare-missing"
    run_compare(source_out, target_out, compare_missing)
    missing = read_jsonl(compare_missing / "diff.jsonl")
    assert any(row["difference_type"] == "ASSET_MISSING" and
               row["asset_kind"] == "conversion_request_closure" for row in missing)

    # same file name but changed critical content
    write_evidence(source, "request-registrations", "conv_request_00001",
                   mutate=lambda record: {**record, "request_identity": "b" * 64})
    source_changed_out = tmp_path / "source-changed-out"
    assert run_inventory_or_preflight(source, source_changed_out).exit_code == 0
    compare_changed = tmp_path / "compare-changed"
    run_compare(source_changed_out, target_out, compare_changed)
    changed = read_jsonl(compare_changed / "diff.jsonl")
    assert any(row["asset_kind"] == "conversion_request_registration" and
               row["difference_type"] == "CONTENT_DIGEST_CONFLICT" for row in changed)


def test_conversion_request_evidence_corrupt_and_identity_mismatch_read_only(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    default_instance(root)
    bad = write_evidence(root, "request-closures", "conv_request_00003",
                         mutate=lambda record: {**record, "project_id": "other"})
    broken, _ = evidence_record("p1", "conv_request_00004", "request-registrations")
    broken_path = root / "projects" / "p1" / "deployment" / "request-registrations" / f"{broken}.json"
    broken_path.parent.mkdir(parents=True, exist_ok=True)
    broken_path.write_text("{broken", encoding="utf-8")
    before = sorted((str(path), path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file())
    out = tmp_path / "out"
    result = run_inventory_or_preflight(root, out)
    assert result.exit_code != 0
    found = codes(out)
    assert "CONVERSION_REQUEST_EVIDENCE_IDENTITY_MISMATCH" in found
    assert "CONVERSION_REQUEST_EVIDENCE_CORRUPT" in found
    path_out = tmp_path / "path-out"
    run_path_check(root, path_out, mapping_file=_mapping_file(tmp_path))
    path_found = codes(path_out)
    assert "CONVERSION_REQUEST_EVIDENCE_IDENTITY_MISMATCH" in path_found
    assert "CONVERSION_REQUEST_EVIDENCE_CORRUPT" in path_found
    after = sorted((str(path), path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file())
    assert before == after
    assert bad.exists() and broken_path.exists()


def _mapping_file(tmp_path: Path) -> Path:
    mapping = tmp_path / "mapping.json"
    mapping.write_text(json.dumps({"version": 1, "rules": []}), encoding="utf-8")
    return mapping
