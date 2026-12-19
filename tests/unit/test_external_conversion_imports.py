"""Imported external conversion artifacts are projected, never faked as jobs."""

from platform_core.conversion_management_service import ConversionManagementService


class _Repository:
    def __init__(self, rows, *, fail=False):
        self.rows = rows
        self.fail = fail

    def list_external_imports(self, *, project_id, algorithm_id="", version_id="",
                              target="", chip_code="", marker="", limit=20, offset=0):
        if self.fail:
            raise RuntimeError("model_artifacts is locked")
        selected = []
        for row in self.rows:
            metadata = row.get("metadata") or {}
            if str(row.get("project_id")) != str(project_id):
                continue
            if str(row.get("artifact_kind")) != "conversion":
                continue
            if str(metadata.get("downloaded_from")) != marker:
                continue
            if algorithm_id and str(row.get("algorithm_id")) != algorithm_id:
                continue
            if version_id and str(row.get("version_id")) != version_id:
                continue
            if target and str(row.get("target")) != target:
                continue
            if chip_code and str(row.get("chip_code") or "").lower() != chip_code.lower():
                continue
            selected.append(row)
        selected.sort(key=lambda row: (row["created_at"], row["artifact_id"]), reverse=True)
        return {"items": selected[offset:offset + limit], "total": len(selected)}


class _Service:
    def __init__(self, rows, *, fail=False):
        self.repository = _Repository(rows, fail=fail)


def _row(**overrides):
    base = {
        "artifact_id": "a1", "project_id": "p", "algorithm_id": "alg", "version_id": "v4",
        "artifact_kind": "conversion", "target": "onnx", "chip_code": "",
        "file_name": "m.onnx", "sha256": "a" * 64, "size_bytes": 10,
        "storage_status": "UPLOADED", "created_at": "2026-12-01T00:00:00+00:00",
        "metadata": {"downloaded_from": "changlian_external_weight",
                     "external_version_id": "9001", "external_weight_id": "w1"},
    }
    base.update(overrides)
    return base


def _service(rows, *, fail=False):
    service = ConversionManagementService.__new__(ConversionManagementService)
    service._delivery_model_artifact_service = lambda: _Service(rows, fail=fail)
    return service


def test_external_imports_excludes_non_imported_and_non_deliverable_rows():
    rows = [
        _row(),
        _row(artifact_id="a2", metadata={"downloaded_from": "local_conversion"}),
        _row(artifact_id="a3", artifact_kind="original", target="original"),
        _row(artifact_id="a4", metadata={}),
    ]
    result = _service(rows).external_conversion_imports("p")
    assert [item["id"] for item in result["items"]] == ["a1"]
    assert result["items"][0]["source"] == "changlian_import"
    assert result["items"][0]["status"] == "imported"
    assert result["items"][0]["available"] is True
    assert "success" not in result["items"][0]


def test_external_imports_apply_target_and_availability_without_claiming_success():
    rows = [
        _row(),
        _row(artifact_id="a2", target="rockchip", chip_code="rk3568", file_name="m.rknn"),
        _row(artifact_id="a3", storage_status="FAILED"),
    ]
    service = _service(rows)
    onnx = service.external_conversion_imports("p", target="onnx")
    assert {item["id"] for item in onnx["items"]} == {"a1", "a3"}
    failed = [item for item in onnx["items"] if item["id"] == "a3"][0]
    assert failed["available"] is False and failed["status"] == "imported"
    rknn = service.external_conversion_imports("p", chip="rk3568")
    assert {item["id"] for item in rknn["items"]} == {"a2"}


def test_external_imports_page_is_authoritative_across_pages():
    rows = [_row(artifact_id=f"a{index}", created_at=f"2026-12-{index:02d}T00:00:00+00:00")
            for index in range(1, 6)]
    service = _service(rows)
    first = service.external_conversion_imports("p", page=1, page_size=2)
    assert first["total"] == 5 and first["has_more"] is True and first["complete"] is True
    assert [item["id"] for item in first["items"]] == ["a5", "a4"]
    last = service.external_conversion_imports("p", page=3, page_size=2)
    assert [item["id"] for item in last["items"]] == ["a1"]
    assert last["has_more"] is False


def test_external_imports_never_claim_completeness_beyond_the_page():
    rows = [_row(artifact_id=f"a{index}") for index in range(1, 40)]
    page = _service(rows).external_conversion_imports("p", page=1, page_size=20)
    assert page["total"] == 39
    assert len(page["items"]) == 20
    assert page["has_more"] is True


def test_imported_rows_carry_no_local_job_identity_or_success_claim():
    rows = [_row(artifact_id="a1", target="rockchip", chip_code="rk3568", file_name="m.rknn")]
    item = _service(rows).external_conversion_imports("p")["items"][0]
    assert "conversion_job_id" not in item
    assert item["status"] == "imported"
    assert item["source"] == "changlian_import"
    for forbidden in ("success", "hardware_verified", "runtime_verified", "validation_status"):
        assert forbidden not in item


def test_a_failing_import_query_is_reported_not_hidden():
    service = _service([_row()], fail=True)
    try:
        service.external_conversion_imports("p")
    except RuntimeError as error:
        assert "unavailable" in str(error)
    else:
        raise AssertionError("a failed import query must surface an error")


def test_local_history_survives_a_failing_import_projection():
    from platform_core.conversion_management_service import ConversionManagementService

    service = ConversionManagementService.__new__(ConversionManagementService)

    class _Projection:
        def query(self, *_args, **_kwargs):
            return {"items": [{"id": "local-job-1"}], "total": 1, "page": 1,
                    "page_size": 20, "total_pages": 1, "complete": True,
                    "unreadable_count": 0, "diagnostics": []}

    service.dependencies = type("D", (), {
        "_CONVERSION_HISTORY_PROJECTION": staticmethod(lambda: _Projection()),
        "deploy_root": staticmethod(lambda _pid: __import__("pathlib").Path(".")),
        "read_json": staticmethod(lambda *_a, **_k: {}),
    })()
    service._overlay_durable_deploy_job = lambda job: job
    service._conversion_history_csc = lambda job: "unknown"
    service.external_conversion_imports = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boom"))
    page = service._conversion_history_page("p", algorithm_id="a", version_id="v", page=1, page_size=20)
    assert [row["id"] for row in page["items"]] == ["local-job-1"]
    assert page["external_imports"]["error"]
    assert page["external_imports"]["items"] == []
