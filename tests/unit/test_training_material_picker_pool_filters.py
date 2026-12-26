from __future__ import annotations

import platform_core.negative_pool as negative_pool


class _StubPool:
    def revision(self) -> str:
        return "7"


def test_pool_filters_use_the_postgres_pool_revision_without_sqlite(monkeypatch):
    from platform_core.training_material_picker_api import _pool_filters

    monkeypatch.setattr(negative_pool, "open_negative_pool", lambda _repository: _StubPool())
    fake_owner = type("PostgresMaterialRepository", (), {})()
    body = _pool_filters(
        fake_owner,
        {"negative_pool_only": True, "negative_category_ids": ["c1"]},
    )
    assert body["negative_pool_revision"] == "7"
    assert "negative_pool_only" in body
