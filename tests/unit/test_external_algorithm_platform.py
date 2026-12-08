from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time

import pytest

from platform_core.external_algorithm_platform import (
    ChangLianClient,
    ChangLianEndpoints,
    ExternalAlgorithmPlatformService,
    ExternalPlatformConfigPayload,
    ExternalPlatformModePayload,
    EndpointPayload,
    PROVIDER_CHANGLIAN,
    SOURCE_EXTERNAL,
    _analysis_is_enabled,
    _analysis_is_visual,
    _analysis_summary,
    algorithm_is_external_readonly,
    assert_external_algorithm_master_data_current,
    mirror_products_to_algorithms,
    resolve_external_training_analysis,
)
from platform_core.algorithms import list_algorithms, save_algorithms
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.secrets import MemorySecretStore


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code

    def json(self):
        return self._body


class FakeSession:
    def __init__(self):
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url.endswith("/internal/auth/test-sign"):
            assert kwargs.get("params") == {"access_key": "ak", "access_secret": "secret"}
            assert "json" not in kwargs
            return FakeResponse({"code": 200, "data": {"timestamp": "100", "nonce": "abc", "signature": "sig"}})
        if url.endswith("/internal/auth/token"):
            assert kwargs["headers"]["Access-Key"] == "ak"
            assert kwargs["headers"]["Timestamp"] == "100"
            return FakeResponse({"code": 200, "data": {"accessToken": "token-1", "tokenType": "Bearer", "expiresIn": 3600}})
        if url.endswith("/internal/base/category/tree"):
            assert kwargs["headers"]["Authorization"] == "Bearer token-1"
            assert "Access-Token" not in kwargs["headers"]
            return FakeResponse({"code": 200, "data": [{"categoryId": "c1", "categoryName": "园区安全"}]})
        raise AssertionError(url)


def test_changlian_auth_chain_uses_test_sign_then_token_then_bearer():
    session = FakeSession()
    client = ChangLianClient(
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=ChangLianEndpoints(),
        session=session,
    )

    body = client.category_tree()

    assert body["data"][0]["categoryId"] == "c1"
    assert [call[1].split("changlian.example")[-1] for call in session.calls] == [
        "/internal/auth/test-sign",
        "/internal/auth/token",
        "/internal/base/category/tree",
    ]


def test_master_switch_stops_saved_and_inflight_provider_clients_without_erasing_credentials(tmp_path: Path):
    session = FakeSession()
    secrets = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: secrets,
        client_factory=lambda **kwargs: ChangLianClient(session=session, **kwargs),
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    ))
    existing_client = service._client()
    assert existing_client.category_tree()["data"][0]["categoryId"] == "c1"
    total_calls = len(session.calls)

    switched = service.set_mode(ExternalPlatformModePayload(mode="local"))
    assert switched["mode"] == "local"
    assert switched["auto_sync_enabled"] is False
    assert switched["auto_publish_enabled"] is False
    assert switched["base_url"] == "https://changlian.example"
    assert switched["credentials"]["configured"] is True
    assert service.repository.config()["credential_ref"]
    # A stale open connection tab still submits mode=external on Save.
    # Only the dedicated master-switch endpoint is authorized to switch it.
    saved_stale_draft = service.save(ExternalPlatformConfigPayload(
        mode="external", base_url="https://updated.example", endpoints=EndpointPayload(),
    ), preserve_mode=True)
    assert saved_stale_draft["mode"] == "local"
    assert saved_stale_draft["base_url"] == "https://updated.example"
    with pytest.raises(PlatformError) as stale_client:
        existing_client.category_tree()
    assert stale_client.value.code == "EXTERNAL_PLATFORM_NOT_ACTIVE"
    with pytest.raises(PlatformError):
        service._client()
    with pytest.raises(PlatformError):
        service.test_connection(ExternalPlatformConfigPayload(
            mode="external", base_url="https://draft.example", access_key="ak", access_secret="secret",
        ))
    with pytest.raises(PlatformError):
        service.diagnose()
    assert len(session.calls) == total_calls, "no saved, draft or preexisting client may call out while off"

    restored = service.set_mode(ExternalPlatformModePayload(mode="external"))
    assert restored["base_url"] == "https://updated.example"
    assert restored["credentials"]["configured"] is True
    assert restored["auto_sync_enabled"] is True
    assert service._client().category_tree()["data"][0]["categoryId"] == "c1"


def test_master_switch_corrupt_config_is_not_overwritten(tmp_path: Path):
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=MemorySecretStore)
    path = service.repository.config_path
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(PlatformError) as error:
        service.set_mode(ExternalPlatformModePayload(mode="local"))
    assert error.value.code == "EXTERNAL_PLATFORM_CONFIG_INVALID"
    assert path.read_text(encoding="utf-8") == "{not json"


def test_old_copied_external_config_is_automatically_off_until_explicit_switch(tmp_path: Path):
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=MemorySecretStore)
    path = service.repository.config_path
    legacy = {
        "mode": "external", "base_url": "https://old-cloud.example",
        "auto_sync_enabled": True, "auto_publish_enabled": True,
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")
    effective = service.repository.config()
    assert effective["mode"] == "local"
    assert effective["auto_sync_enabled"] is False
    assert effective["auto_publish_enabled"] is False
    assert effective["base_url"] == "https://old-cloud.example"
    assert json.loads(path.read_text(encoding="utf-8")) == legacy

    # Even saving a connection form still cannot turn on legacy networking.
    service.repository.save_config({
        **legacy, "provider": "changlian", "endpoints": {},
    }, preserve_mode=True)
    assert service.repository.config()["mode"] == "local"
    service.set_mode(ExternalPlatformModePayload(mode="external"))
    assert service.repository.config()["mode"] == "external"
    assert service.repository.config()["mode_confirmed_at"]


def test_saved_changlian_credentials_share_one_auth_exchange_across_request_clients(tmp_path: Path):
    """Each API handler builds a client; it should not re-sign and re-token every GET."""
    calls = []
    lock = threading.Lock()

    class CountingSession:
        def request(self, method, url, **kwargs):
            path = url.split("changlian.example")[-1]
            with lock:
                calls.append((path, kwargs))
            if path == "/internal/auth/test-sign":
                time.sleep(0.005)
                return FakeResponse({"code": 200, "data": {"timestamp": "100", "nonce": "abc", "signature": "sig"}})
            if path == "/internal/auth/token":
                return FakeResponse({"code": 200, "data": {"accessToken": "token-shared", "tokenType": "Bearer", "expiresIn": 3600}})
            if path == "/internal/base/category/tree":
                assert kwargs["headers"]["Authorization"] == "Bearer token-shared"
                return FakeResponse({"code": 200, "data": []})
            if path == "/internal/auth/logout":
                return FakeResponse({"code": 200, "data": True})
            raise AssertionError(path)

    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path, secret_store_factory=lambda: memory,
        client_factory=lambda **kwargs: ChangLianClient(session=CountingSession(), **kwargs),
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    ))
    clients = [service._client() for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert all(response["data"] == [] for response in pool.map(lambda c: c.category_tree(), clients))
    assert sum(path == "/internal/auth/test-sign" for path, _ in calls) == 1
    assert sum(path == "/internal/auth/token" for path, _ in calls) == 1
    assert sum(path == "/internal/base/category/tree" for path, _ in calls) == 8

    service._client().logout()
    service._client().category_tree()
    assert sum(path == "/internal/auth/token" for path, _ in calls) == 2

    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="rotated-secret", endpoints=EndpointPayload(),
    ))
    service._client().category_tree()
    assert sum(path == "/internal/auth/token" for path, _ in calls) == 3


def test_saved_changlian_token_401_invalidates_without_replaying_post(tmp_path: Path):
    events = []
    token_number = 0

    class RevocationSession:
        def request(self, method, url, **kwargs):
            nonlocal token_number
            path = url.split("changlian.example")[-1]
            events.append((method, path))
            if path == "/internal/auth/test-sign":
                return FakeResponse({"code": 200, "data": {"timestamp": "100", "nonce": "abc", "signature": "sig"}})
            if path == "/internal/auth/token":
                token_number += 1
                return FakeResponse({"code": 200, "data": {"accessToken": f"token-{token_number}", "expiresIn": 3600}})
            if path == "/internal/algorithm/algorithm-version/add":
                return FakeResponse({"code": 401, "message": "revoked"}, status_code=401)
            if path == "/internal/base/category/tree":
                assert kwargs["headers"]["Authorization"] == f"Bearer token-{token_number}"
                return FakeResponse({"code": 200, "data": []})
            raise AssertionError(path)

    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path, secret_store_factory=lambda: memory,
        client_factory=lambda **kwargs: ChangLianClient(session=RevocationSession(), **kwargs),
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    ))
    service._client().category_tree()
    assert token_number == 1

    with pytest.raises(RuntimeError, match="HTTP 401"):
        service._client()._request("POST", "/internal/algorithm/algorithm-version/add", auth=True, json={"analysisId": 1})
    assert sum(path == "/internal/algorithm/algorithm-version/add" for _, path in events) == 1
    assert token_number == 1  # A failed mutation must not be posted again.

    service._client().category_tree()
    assert token_number == 2
    assert sum(path == "/internal/auth/test-sign" for _, path in events) == 2


def test_changlian_draft_auth_does_not_share_saved_token(tmp_path: Path):
    memory = MemorySecretStore()
    sessions = []

    def new_client(**kwargs):
        session = FakeSession()
        sessions.append(session)
        return ChangLianClient(session=session, **kwargs)

    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path, secret_store_factory=lambda: memory, client_factory=new_client,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    ))
    service._client().category_tree()
    assert len(sessions[0].calls) == 3
    service._client().category_tree()
    assert len(sessions[1].calls) == 1  # Saved token is reused by the next client.

    draft = ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    )
    service._client_for_payload(draft).category_tree()
    assert len(sessions[2].calls) == 3  # Test-connection credentials never enter the saved cache.


def test_changlian_default_endpoints_match_documented_core_contract():
    endpoints = ChangLianEndpoints()
    assert endpoints.test_sign == "/internal/auth/test-sign"
    assert endpoints.token == "/internal/auth/token"
    assert endpoints.category_tree == "/internal/base/category/tree"
    assert endpoints.product_list == "/internal/algorithm/product-ai/listAll"
    assert endpoints.analysis_by_product == "/internal/algorithm/algorithm-analysis/listByProduct/{productId}"
    assert endpoints.compute_platform_list == "/internal/base/compute-platform/listAll"
    assert endpoints.version_create == "/internal/algorithm/algorithm-version/add"
    assert endpoints.weight_create == "/internal/algorithm/algorithm-weight/add"
    assert endpoints.logout == "/internal/auth/logout"
    assert endpoints.category_list == "/internal/base/category/list"
    assert endpoints.category_list_all == "/internal/base/category/listAll"
    assert endpoints.product_list_page == "/internal/algorithm/product-ai/list"
    assert endpoints.product_detail == "/internal/algorithm/product-ai/getInfo/{productId}"
    assert endpoints.analysis_list_page == "/internal/algorithm/algorithm-analysis/list"
    assert endpoints.analysis_list_all == "/internal/algorithm/algorithm-analysis/listAll"
    assert endpoints.analysis_detail == "/internal/algorithm/algorithm-analysis/getInfo/{analysisId}"
    assert endpoints.compute_platform_list_page == "/internal/base/compute-platform/list"
    assert endpoints.version_edit == "/internal/algorithm/algorithm-version/edit"
    assert endpoints.version_remove == "/internal/algorithm/algorithm-version/remove/{algoVersionIds}"
    assert endpoints.version_list_page == "/internal/algorithm/algorithm-version/list"
    assert endpoints.version_list_by_product == "/internal/algorithm/algorithm-version/listByProduct/{productId}"
    assert endpoints.version_list_by_analysis == "/internal/algorithm/algorithm-version/listByAnalysis/{analysisId}"
    assert endpoints.version_list_all == "/internal/algorithm/algorithm-version/listAll"
    assert endpoints.version_detail == "/internal/algorithm/algorithm-version/getInfo/{algoVersionId}"
    assert endpoints.weight_edit == "/internal/algorithm/algorithm-weight/edit"
    assert endpoints.weight_remove == "/internal/algorithm/algorithm-weight/remove/{weightIds}"
    assert endpoints.weight_list_page == "/internal/algorithm/algorithm-weight/list"
    assert endpoints.weight_list_by_version == "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}"
    assert endpoints.weight_list_by_product == "/internal/algorithm/algorithm-weight/listByProduct/{productId}"
    assert endpoints.weight_detail == "/internal/algorithm/algorithm-weight/getInfo/{weightId}"


def test_changlian_legacy_endpoint_paths_migrate_to_internal_namespaces():
    endpoints = ChangLianEndpoints.from_mapping({
        "category_tree": "/algorithm-category/tree",
        "product_list": "/algorithm-product/listAll",
        "analysis_by_product": "/algorithm-product-analysis/listByProduct/{productId}",
        "compute_platform_list": "/compute-platform/listAll",
        "version_create": "/algorithm-version/add",
        "weight_create": "/algorithm-weight/add",
    })

    assert endpoints.category_tree == "/internal/base/category/tree"
    assert endpoints.product_list == "/internal/algorithm/product-ai/listAll"
    assert endpoints.analysis_by_product == "/internal/algorithm/algorithm-analysis/listByProduct/{productId}"
    assert endpoints.compute_platform_list == "/internal/base/compute-platform/listAll"
    assert endpoints.version_create == "/internal/algorithm/algorithm-version/add"
    assert endpoints.weight_create == "/internal/algorithm/algorithm-weight/add"


class NeverCalledSession:
    def __init__(self):
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError("invalid mutation payload must fail before any HTTP request")


@pytest.mark.parametrize(
    "payload",
    [
        {"versionName": "正式版本 V1"},
        {"analysisId": 101, "productId": 201, "versionName": "正式版本 V1"},
    ],
)
def test_version_create_requires_exactly_one_analysis_or_product(payload):
    session = NeverCalledSession()
    client = ChangLianClient(
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=ChangLianEndpoints(),
        session=session,
    )

    with pytest.raises(ValueError, match="二选一"):
        client.version_create(payload)

    assert session.calls == []


class MutationSession:
    def __init__(self):
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url.endswith("/internal/algorithm/algorithm-version/add"):
            return FakeResponse({"code": 200, "data": 501})
        if url.endswith("/internal/algorithm/algorithm-weight/add"):
            return FakeResponse({"code": 200, "data": 701})
        if url.endswith("/internal/algorithm/algorithm-weight/edit"):
            return FakeResponse({"code": 200, "data": True})
        raise AssertionError(url)


def _authenticated_mutation_client(session):
    client = ChangLianClient(
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=ChangLianEndpoints(),
        session=session,
    )
    client._token = "token-1"
    client._token_expires_at = 10**18
    return client


def test_version_create_allows_optional_version_name_and_version_no():
    session = MutationSession()
    client = _authenticated_mutation_client(session)

    body = client.version_create({"analysisId": 101})

    assert body == {"code": 200, "data": 501}
    _, url, kwargs = session.calls[-1]
    assert url.endswith("/internal/algorithm/algorithm-version/add")
    assert kwargs["json"] == {"analysisId": 101}
    assert kwargs["headers"]["Authorization"] == "Bearer token-1"


def test_weight_create_requires_only_algo_version_id_at_official_client_layer():
    missing = NeverCalledSession()
    client = ChangLianClient(
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=ChangLianEndpoints(),
        session=missing,
    )
    with pytest.raises(ValueError, match="algoVersionId"):
        client.weight_create({"fileName": "best.pt"})
    assert missing.calls == []

    session = MutationSession()
    client = _authenticated_mutation_client(session)
    body = client.weight_create({
        "algoVersionId": 501,
        "computePlatformId": 91,
        "fileName": "best.pt",
        "filePath": "https://models.example/best.pt",
    })

    assert body == {"code": 200, "data": 701}
    _, url, kwargs = session.calls[-1]
    assert url.endswith("/internal/algorithm/algorithm-weight/add")
    assert kwargs["json"] == {
        "algoVersionId": 501,
        "computePlatformId": 91,
        "fileName": "best.pt",
        "filePath": "https://models.example/best.pt",
    }
    assert "chipCode" not in kwargs["json"]


def test_changlian_auth_audit_redacts_credentials_before_callback():
    session = FakeSession()
    events = []
    client = ChangLianClient(
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=ChangLianEndpoints(),
        session=session,
        audit_callback=events.append,
    )

    client.category_tree()

    signature = next(event for event in events if event.get("operation") == "auth_signature")
    assert signature["request"]["params"] == {"access_key": "***", "access_secret": "***"}
    token = next(event for event in events if event.get("operation") == "auth_token")
    assert token["request"]["headers"]["Access-Key"] == "***"
    assert token["request"]["headers"]["Signature"] == "***"
    category = next(event for event in events if event.get("operation") == "category_list")
    assert category["request"]["headers"]["Authorization"] == "***"
    assert "Access-Token" not in category["request"]["headers"]


def test_external_mirror_preserves_local_and_existing_versions(tmp_path: Path):
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [
        {
            "id": "local-1",
            "name": "本地历史算法",
            "versions": [],
            "current_version_id": None,
        },
        {
            "id": "external-old",
            "name": "旧名称",
            "source_type": SOURCE_EXTERNAL,
            "provider_type": PROVIDER_CHANGLIAN,
            "external_product_id": "p1",
            "versions": [{"id": "v1", "version_name": "V1"}],
            "current_version_id": "v1",
            "version_operations": [],
        },
    ])

    result = mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "抽烟检测", "categoryId": "c1"}],
        categories=[{"categoryId": "c1", "categoryName": "行为分析"}],
        analyses_by_product={"p1": [{"analysisId": "a1", "analysisName": "视觉智能分析", "analysisType": 1, "status": 1, "computePlatformIds": ["gpu"]}]},
        synced_at="2026-09-17T00:00:00Z",
    )

    rows = list_algorithms(path)
    local = next(row for row in rows if row["id"] == "local-1")
    external = next(row for row in rows if row.get("external_product_id") == "p1")

    assert result["updated"] == 1
    assert local["name"] == "本地历史算法"
    assert external["name"] == "抽烟检测"
    assert external["external_analysis_id"] == "a1"
    assert external["external_analyses"] == [{
        "analysis_id": "a1",
        "analysis_name": "视觉智能分析",
        "analysis_type": "1",
        "status": "1",
        "compute_platform_ids": ["gpu"],
    }]
    assert external["external_category_id"] == "c1"
    assert external["versions"] == [{"id": "v1", "version_name": "V1"}]
    assert external["current_version_id"] == "v1"
    assert external["master_data_readonly"] is True
    assert algorithm_is_external_readonly(path, external["id"]) is True


def test_missing_external_product_is_suspected_and_preserves_versions(tmp_path: Path):
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [
        {
            "id": "external-p1",
            "name": "抽烟检测",
            "source_type": SOURCE_EXTERNAL,
            "provider_type": PROVIDER_CHANGLIAN,
            "external_product_id": "p1",
            "external_active": True,
            "versions": [{"id": "v1"}],
            "current_version_id": "v1",
        },
        {
            "id": "local-keep",
            "name": "本地算法",
            "versions": [],
            "current_version_id": None,
        },
    ])

    result = mirror_products_to_algorithms(
        algorithms_path=path,
        products=[],
        categories=[],
        analyses_by_product={},
        synced_at="2026-09-17T00:00:00Z",
    )

    rows = list_algorithms(path)
    assert result["deleted"] == 0
    assert result["suspected_deleted"] == 1
    assert result["inactivated"] == 0
    external = next(row for row in rows if row["id"] == "external-p1")
    assert external["external_deletion_status"] == "SUSPECTED_DELETED"
    assert external["versions"] == [{"id": "v1"}]
    assert {row["id"] for row in rows} == {"local-keep", "external-p1"}


def test_remote_status_two_is_retained_as_inactive_not_deleted(tmp_path: Path):
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [
        {
            "id": "external-p1",
            "name": "抽烟检测",
            "source_type": SOURCE_EXTERNAL,
            "provider_type": PROVIDER_CHANGLIAN,
            "external_product_id": "p1",
            "external_active": True,
            "versions": [{"id": "v1"}],
            "current_version_id": "v1",
        },
    ])

    result = mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{
            "productId": "p1",
            "productName": "抽烟检测",
            "categoryId": "c1",
            "status": 2,
        }],
        categories=[{"categoryId": "c1", "categoryName": "行为分析"}],
        analyses_by_product={"p1": []},
        synced_at="2026-09-17T00:00:00Z",
    )

    rows = list_algorithms(path)
    assert result["deleted"] == 0
    assert len(rows) == 1
    assert rows[0]["external_active"] is False
    assert rows[0]["external_status"] == "2"
    assert rows[0]["versions"] == [{"id": "v1"}]


class FakeChangLianClient:
    def __init__(self, **_kwargs):
        pass

    def probe(self):
        return {"ok": True, "provider": "changlian", "auth": "ok"}

    def category_tree(self):
        return {"data": [{"categoryId": "c1", "categoryName": "园区", "children": []}]}

    def products(self, **_filters):
        return {"data": [{"productId": "p1", "productName": "抽烟检测", "categoryId": "c1", "status": 1, "productType": 3}]}

    def product_info(self, product_id):
        assert product_id == "p1"
        return {"data": {"productId": "p1", "productName": "抽烟检测", "categoryId": "c1", "status": 1, "productType": 3}}

    def analyses(self, product_id):
        assert product_id == "p1"
        return {"data": [{"analysisId": "a1", "analysisName": "视觉智能分析", "analysisType": 1, "status": 1}]}

    def analysis_info(self, analysis_id):
        assert analysis_id == "a1"
        return {"data": {
            "analysisId": "a1",
            "productId": "p1",
            "analysisName": "视觉智能分析",
            "analysisType": 1,
            "status": 1,
        }}

    def compute_platforms(self):
        return {"data": [{"computePlatformId": "cp1", "computePlatformName": "ONNX"}]}

    def version_list_by_product(self, product_id):
        assert product_id == "p1"
        return {"data": [{"algoVersionId": "av1", "productId": "p1", "weightCount": 1}]}

    def weight_list_by_version(self, algo_version_id):
        assert algo_version_id == "av1"
        return {"data": [{"weightId": "w1", "algoVersionId": "av1"}]}


class NestedCategoryChangLianClient(FakeChangLianClient):
    def category_tree(self):
        return {
            "data": [{
                "categoryId": "root",
                "categoryName": "安全",
                "children": [{
                    "categoryId": "child",
                    "categoryName": "行为安全",
                    "children": [{
                        "categoryId": "leaf",
                        "categoryName": "抽烟",
                    }],
                }],
            }],
        }


def test_connection_and_diagnostics_count_full_category_tree(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=NestedCategoryChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))

    tested = service.test_connection()
    diagnosed = service.diagnose()

    tested_categories = next(row for row in tested["steps"] if row["key"] == "categories")
    diagnosed_categories = next(row for row in diagnosed["steps"] if row["key"] == "categories")
    assert tested_categories["count"] == 3
    assert diagnosed_categories["count"] == 3
    assert diagnosed["category_sample_available"] is True


def test_external_migration_preflight_distinguishes_new_missing_and_incomplete_without_mutation(tmp_path):
    class MigrationSource(FakeChangLianClient):
        base_url = 'https://isolated.example'

        def weight_list_by_version(self, version):
            return {'data': [{'weightId':'w1','algoVersionId':version,'filePath':'/fixture/weight.pt','fileSha256':'a'*64}]}

    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=lambda: memory,
                                               client_factory=MigrationSource)
    service.save(ExternalPlatformConfigPayload(mode='external', provider='changlian', base_url='https://isolated.example',
                                               access_key='test-key', access_secret='isolated-value', endpoints=EndpointPayload()))
    path = tmp_path / 'projects' / 'p-local' / 'algorithms.json'
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    project = 'p-local'
    preflight = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1'])
    assert preflight['can_start'] and preflight['counts']['algorithms_new'] == 1
    assert preflight['counts']['versions_new'] == preflight['counts']['weights_to_download'] == 1
    assert list_algorithms(path) == [] and service.repository.history() == []
    missing = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1','missing'])
    assert missing['counts']['remote_missing'] == 1 and not missing['can_start']
    source = MigrationSource()
    source.version_list_by_product = lambda _: {'data':{'rows':[],'total':1}}
    with pytest.raises(PlatformError) as error:
        service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1'], client=source)
    assert error.value.code == 'MIGRATION_REMOTE_PAGE_INCOMPLETE'


def test_external_migration_worker_scopes_and_recovers_real_downloads(tmp_path, monkeypatch):
    import hashlib
    import sqlite3
    from contextlib import closing
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.external_algorithm_platform import external_algorithm_platform_router
    from platform_core.external_weight_tasks import ExternalWeightDownloadHandler
    from platform_core.model_artifacts import ModelArtifactRepository
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRepository
    from platform_core.version_retirement_store import upsert_tombstone

    files = {'/first.onnx': b'isolated-converted-model-v1', '/second.onnx': b'isolated-converted-model-v2'}
    requests = []
    unavailable = {'/second.onnx'}

    class DownloadSource(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path in unavailable:
                self.send_error(503)
                return
            payload = files[self.path]
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), DownloadSource) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        class MigrationSource(FakeChangLianClient):
            base_url = 'https://isolated.example'

            def products(self, **filters):
                return {'data': [*super().products(**filters)['data'], *[
                    {'productId':product_id, 'productName':'同名算法', 'categoryId':'c1', 'status':1, 'productType':3}
                    for product_id in ('p2', 'out-of-scope')
                ]]}

            def product_info(self, product_id):
                return {'data': next(row for row in self.products()['data'] if row['productId'] == product_id)}

            def analyses(self, product_id):
                return super().analyses(product_id) if product_id == 'p1' else {'data': []}

            def version_list_by_product(self, product_id):
                assert product_id in {'p1','p2'}
                if product_id == 'p2':
                    return {'data':[{'algoVersionId':'p2-first','productId':'p2','weightCount':0}]}
                return {'data': [{'algoVersionId': version, 'productId':product_id, 'weightCount':1}
                                 for version in ('first', 'second')]}

            def weight_list_by_version(self, version):
                if version == 'p2-first':
                    return {'data':[]}
                name = f'{version}.onnx'
                payload = files[f'/{name}']
                return {'data': [{'weightId': f'w-{version}', 'algoVersionId': version, 'fileName': name,
                                  'filePath': f'http://127.0.0.1:{server.server_port}/{name}',
                                  'fileSha256': hashlib.sha256(payload).hexdigest(), 'fileSize': len(payload),
                                  'computePlatformId': 'cp1'}]}

        try:
            memory = MemorySecretStore()
            repository = TaskRepository(tmp_path / 'tasks.sqlite3')
            artifacts = ArtifactStore(tmp_path / 'task-artifacts')
            service = ExternalAlgorithmPlatformService(
                data_dir=tmp_path, secret_store_factory=lambda: memory, client_factory=MigrationSource,
                task_repository_factory=lambda: repository, task_artifacts_factory=lambda: artifacts,
            )
            service.save(ExternalPlatformConfigPayload(mode='external', provider='changlian', base_url='https://isolated.example',
                                                       access_key='test-key', access_secret='isolated-value', endpoints=EndpointPayload()))
            # Permit only the isolated HTTP fixture via the existing private-download option.
            download_pending = service.download_pending_weights
            monkeypatch.setattr(service, 'download_pending_weights', lambda **kwargs: download_pending(allow_private=True, **kwargs))
            handler = ExternalWeightDownloadHandler(tmp_path)
            monkeypatch.setattr(handler, '_service', lambda: service)
            scheduler = Scheduler(repository, artifacts, 'migration-worker', {TaskKind.EXTERNAL_WEIGHT_DOWNLOAD:handler},
                                  {'external.weight.download'})
            project = 'p-local'
            path = tmp_path / 'projects' / project / 'algorithms.json'
            path.parent.mkdir(parents=True)
            store = open_algorithm_repository(path)
            save_algorithms(path, [])
            monkeypatch.setattr(ExternalAlgorithmPlatformService, '_client', lambda _self: MigrationSource())
            api = FastAPI()
            api.include_router(external_algorithm_platform_router(
                data_dir=tmp_path, get_project=lambda pid: None, algorithms_file=lambda pid: path,
                secret_store_factory=lambda: memory, task_repository_factory=lambda: repository,
                task_artifacts_factory=lambda: artifacts,
            ))
            http = TestClient(api)
            prefix = '/api/v63/external-algorithm-platform/migration'
            query = {'project_id': project}
            mirror_products_to_algorithms(algorithms_path=path, products=[{'productId':'unselected','productName':'保留'}],
                                          categories=[], analyses_by_product={}, synced_at='2026-01-01T00:00:00+00:00')
            before = next(row for row in store.read_all() if row['external_product_id'] == 'unselected')
            assert len(http.get(prefix + '/products', params=query).json()['items']) == 3
            plan = http.post(prefix + '/preflight', params=query, json={'product_ids':['p1']}).json()
            response = http.post(prefix + '/tasks', params=query, json={'product_ids':['p1'], 'revision':plan['revision']})
            assert response.status_code == 202
            receipt = response.json()
            assert receipt['task_id'] == plan['task_id'] and receipt['status'] == 'QUEUED'
            assert scheduler.run_once() is True
            finished = http.get(prefix + '/tasks/' + receipt['task_id'], params=query).json()
            assert finished['status'] == 'PARTIAL_SUCCESS', (finished['error'], finished['result'])
            assert finished['result']['weights']['downloaded'] == 1
            assert finished['result']['weights']['failed'] >= 1
            assert store.read_one(before['id']) == before
            algorithm = next(row for row in store.read_all() if row['external_product_id'] == 'p1')
            assert len(algorithm['versions']) == 2
            converted = ModelArtifactRepository(tmp_path, read_only=True).list_external_imports(project_id=project)
            assert converted['total'] == 1
            assert requests.count('/first.onnx') == 1
            with pytest.raises(PlatformError, match='迁移任务不存在'):
                service.migration_status('another-project', receipt['task_id'])

            unavailable.clear()
            assert service.migration_status(project, receipt['task_id'], action='retry')['status'] == 'QUEUED'
            assert scheduler.run_once() is True
            recovered = service.migration_status(project, receipt['task_id'])
            assert recovered['result']['weights']['downloaded'] == 1, recovered
            assert recovered['result']['weights']['failed'] == 0
            assert service.enqueue_migration(project, ['p1'], plan['revision'])['task_id'] == receipt['task_id']
            assert requests.count('/first.onnx') == 1
            matched = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1'])
            assert matched['counts']['versions_existing'] == matched['counts']['weights_reusable'] == 2
            assert ModelArtifactRepository(tmp_path, read_only=True).list_external_imports(project_id=project)['total'] == 2
            files['/first.onnx'] = b'isolated-converted-model-v3'
            changed = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1'])
            assert changed['counts']['content_changed'] == changed['counts']['weights_to_download'] == 1
            assert service.enqueue_migration(project, ['p1'], changed['revision'])['task_id'] != receipt['task_id']
            assert scheduler.run_once() is True
            assert requests.count('/first.onnx') == 2
            assert len(store.read_one(algorithm['id'])['versions']) == 2

            combined = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p2','p1'])
            assert combined['counts']['algorithms_new'] == combined['counts']['versions_new'] == 1
            receipt_all = service.enqueue_migration(project, ['p1','p2'], combined['revision'])
            assert receipt_all['task_id'] == combined['task_id']
            assert scheduler.run_once() is True
            assert sorted(row['external_product_id'] for row in store.read_all()) == ['p1','p2','unselected']
            second_algorithm = next(row for row in store.read_all() if row['external_product_id'] == 'p2')
            assert [row['external_version_id'] for row in second_algorithm['versions']] == ['p2-first']

            retired_id = next(row['id'] for row in algorithm['versions'] if row['external_version_id'] == 'second')
            with closing(sqlite3.connect(AlgorithmSqlStore(path).db_path)) as connection:
                upsert_tombstone(connection, project_id=project, algorithm_id=algorithm['id'], version_id=retired_id,
                                 state='RETIRED', operation_id='fixture-retirement', now='2026-12-03T00:00:00+08:00')
                connection.commit()
            files['/second.onnx'] = b'remote-still-exposes-retired-version'
            retired = service.migration_preflight(project_id=project, algorithms_path=path, product_ids=['p1'])
            assert retired['counts']['retired_versions'] == 1
            second_transfers = requests.count('/second.onnx')
            service.enqueue_migration(project, ['p1'], retired['revision'])
            assert scheduler.run_once() is True
            assert requests.count('/second.onnx') == second_transfers
        finally:
            server.shutdown()
            thread.join()


def test_service_sync_saves_redacted_config_cache_history_and_mirror(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    config = service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example/",
        access_key="ak-123",
        access_secret="secret-456",
        endpoints=EndpointPayload(),
    ))
    assert config["base_url"] == "https://changlian.example"
    assert config["credentials"]["configured"] is True
    assert "secret-456" not in str(config)

    algorithms_path = tmp_path / "project" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(project_id="p-local", algorithms_path=algorithms_path)

    assert result["ok"] is True
    assert result["mirror"]["added"] == 1
    assert service.repository.cache()["products"][0]["productId"] == "p1"
    assert service.repository.history()[0]["status"] == "success"
    row = list_algorithms(algorithms_path)[0]
    assert row["external_product_id"] == "p1"
    assert row["source_type"] == SOURCE_EXTERNAL


def test_empty_sync_retains_algorithm_and_never_calls_purger(tmp_path: Path):
    calls = []

    class CompleteListClient(FakeChangLianClient):
        state = {"rows": []}

        def products(self, **filters):
            calls.append(dict(filters))
            return {"data": list(self.state["rows"])}

    class Purger:
        def __init__(self):
            self.items = []

        def purge(self, project_id, algorithm):
            current = next(
                row for row in list_algorithms(algorithms_path)
                if row["id"] == algorithm["id"]
            )
            assert current["external_active"] is False
            assert current["external_status"] == "deleted_pending_cleanup"
            assert current["external_delete_pending"] is True
            self.items.append((project_id, algorithm["id"], algorithm["external_product_id"]))
            return {
                "tasks_deleted": 2,
                "artifacts_deleted": 3,
                "remote_objects_deleted": 3,
                "publications_deleted": 1,
            }

    memory = MemorySecretStore()
    purger = Purger()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=CompleteListClient,
        local_purger=purger,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    algorithms_path = tmp_path / "project-hard-delete" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [{
        "id": "external-p1",
        "name": "已从远端删除",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_product_id": "p1",
        "external_active": True,
        "versions": [{"id": "v1"}],
        "current_version_id": "v1",
    }])

    result = service.sync(
        project_id="project-hard-delete",
        algorithms_path=algorithms_path,
    )

    assert calls[-1].get("status") == ""
    assert purger.items == []
    assert result["mirror"]["deleted"] == 0
    retained = list_algorithms(algorithms_path)[0]
    assert retained["external_deletion_status"] == "SUSPECTED_DELETED"
    assert retained["versions"] == [{"id": "v1"}]
    assert retained["external_active"] is True
    assert all(result["sync"]["counts"][key] == 0 for key in (
        "algorithms_purged", "tasks_deleted", "artifacts_deleted", "remote_objects_deleted", "publications_deleted"))


def test_suspected_missing_algorithm_does_not_invoke_destructive_purger(tmp_path: Path):
    class MissingProductClient(FakeChangLianClient):
        def products(self, **_filters):
            return {"data": []}

    class FailingPurger:
        def purge(self, _project_id, algorithm):
            assert algorithm["external_active"] is False
            assert algorithm["external_delete_pending"] is True
            raise RuntimeError("object storage delete denied")

    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=MissingProductClient,
        local_purger=FailingPurger(),
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    algorithms_path = tmp_path / "project-delete-failed" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [{
        "id": "external-p1",
        "name": "待删除算法",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_product_id": "p1",
        "external_active": True,
        "versions": [{"id": "v1"}],
        "current_version_id": "v1",
    }])

    service.sync(project_id="project-delete-failed", algorithms_path=algorithms_path)
    retained = list_algorithms(algorithms_path)
    assert len(retained) == 1
    assert retained[0]["external_active"] is True
    assert retained[0]["external_deletion_status"] == "SUSPECTED_DELETED"
    assert not retained[0].get("external_delete_pending")
    assert retained[0]["versions"] == [{"id": "v1"}]


def test_reappeared_external_algorithm_cannot_revoke_confirmed_cleanup_marker(tmp_path: Path):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-reappeared" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [{
        "id": "external-p1",
        "name": "曾待删除算法",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_product_id": "p1",
        "external_active": False,
        "external_status": "deleted_pending_cleanup",
        "external_delete_pending": True,
        "external_delete_pending_at": "2026-10-04T00:00:00+00:00",
        "versions": [{"id": "v1"}],
        "current_version_id": "v1",
    }])

    result = service.sync(
        project_id="project-reappeared",
        algorithms_path=algorithms_path,
    )

    assert result["ok"] is True
    row = list_algorithms(algorithms_path)[0]
    assert row["external_active"] is False
    assert row["external_status"] == "deleted_pending_cleanup"
    assert row["external_delete_pending"] is True
    assert row["external_delete_pending_at"] == "2026-10-04T00:00:00+00:00"
    assert row["versions"] == [{"id": "v1"}]


def test_sync_rejects_concurrent_project_sync_without_mutating_state(tmp_path: Path):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-sync-busy" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    before_cache = service.repository.cache()
    lock = service._sync_lock("p-sync-busy")

    with lock.acquire(timeout=0):
        with pytest.raises(Exception) as error:
            service.sync(project_id="p-sync-busy", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_PLATFORM_SYNC_BUSY"
    assert getattr(error.value, "status_code", 409) == 409
    assert list_algorithms(algorithms_path) == []
    assert service.repository.cache() == before_cache
    assert service.repository.history() == []


def test_sync_cache_write_failure_does_not_mutate_algorithm_mirror(tmp_path: Path, monkeypatch):
    import platform_core.external_algorithm_platform as platform_module

    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-cache-failure" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    mirror_calls = []

    monkeypatch.setattr(
        platform_module,
        "mirror_products_to_algorithms",
        lambda **kwargs: mirror_calls.append(kwargs) or {"added": 1},
    )
    monkeypatch.setattr(
        service.repository,
        "save_cache",
        lambda _value: (_ for _ in ()).throw(OSError("disk full")),
    )

    with pytest.raises(Exception) as error:
        service.sync(project_id="p-cache-failure", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_PLATFORM_SYNC_FAILED"
    assert mirror_calls == []
    assert list_algorithms(algorithms_path) == []
    assert service.repository.history()[0]["status"] == "failed"


def test_sync_mirror_failure_restores_previous_master_data_cache(tmp_path: Path, monkeypatch):
    import platform_core.external_algorithm_platform as platform_module

    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-mirror-failure" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    previous_cache = {
        "provider": "changlian",
        "synced_at": "2026-09-18T12:00:00Z",
        "categories": [{"categoryId": "old-category"}],
        "products": [{"productId": "old-product"}],
        "analyses_by_product": {"old-product": [{"analysisId": "old-analysis"}]},
        "compute_platforms": [{"computePlatformId": "old-compute"}],
    }
    service.repository.save_cache(previous_cache)

    monkeypatch.setattr(
        platform_module,
        "mirror_products_to_algorithms",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("sqlite mirror failed")),
    )

    with pytest.raises(Exception) as error:
        service.sync(project_id="p-mirror-failure", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_PLATFORM_SYNC_FAILED"
    restored = service.repository.cache()
    assert restored["synced_at"] == previous_cache["synced_at"]
    assert restored["products"] == previous_cache["products"]
    assert restored["analyses_by_product"] == previous_cache["analyses_by_product"]
    assert restored["compute_platforms"] == previous_cache["compute_platforms"]
    assert list_algorithms(algorithms_path) == []
    assert service.repository.history()[0]["status"] == "failed"


def test_sync_binds_algorithm_mirror_to_master_data_digest(tmp_path: Path):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-digest" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    service.sync(project_id="p-digest", algorithms_path=algorithms_path)

    cache = service.repository.cache()
    row = list_algorithms(algorithms_path)[0]
    assert len(cache["master_data_digest"]) == 64
    assert row["external_master_data_digest"] == cache["master_data_digest"]
    assert_external_algorithm_master_data_current(tmp_path, row)


def test_readiness_and_training_guard_reject_stale_project_master_data(tmp_path: Path):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    algorithms_path = tmp_path / "project-stale-digest" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="p-stale-digest", algorithms_path=algorithms_path)
    row = list_algorithms(algorithms_path)[0]

    changed_cache = dict(service.repository.cache())
    changed_cache["master_data_digest"] = "f" * 64
    service.repository.save_cache(changed_cache)

    readiness = service.readiness(algorithms_path=algorithms_path)
    project = next(item for item in readiness["checks"] if item["key"] == "project_algorithms")
    assert project["status"] == "blocked"
    assert "旧主数据" in project["detail"]
    assert readiness["ready"] is False

    with pytest.raises(Exception) as error:
        assert_external_algorithm_master_data_current(tmp_path, row)
    assert getattr(error.value, "code", "") == "EXTERNAL_MASTER_DATA_STALE"
    assert getattr(error.value, "status_code", 409) == 409


def test_auto_sync_due_uses_fixed_china_time_slots_and_manual_sync_does_not_consume_them(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        auto_sync_enabled=False,
        auto_sync_interval_seconds=600,
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))

    before_first = datetime(2026, 9, 24, 23, 59, tzinfo=timezone.utc)
    first_slot = datetime(2026, 9, 25, 0, 0, tzinfo=timezone.utc)
    assert service.auto_sync_due(now=before_first) is False
    assert service.auto_sync_due(now=first_slot) is True

    service.repository.append_history({
        "id": "manual-after-eight",
        "sync_type": "manual",
        "status": "success",
        "finished_at": "2026-09-25T00:05:00Z",
    })
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 0, 6, tzinfo=timezone.utc)) is True

    service.repository.append_history({
        "id": "auto-eight",
        "sync_type": "auto",
        "status": "success",
        "finished_at": "2026-09-25T00:07:00Z",
    })
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 3, 59, tzinfo=timezone.utc)) is False
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 4, 0, tzinfo=timezone.utc)) is True

    service.repository.append_history({
        "id": "auto-noon-failed",
        "sync_type": "auto",
        "status": "failed",
        "finished_at": "2026-09-25T04:01:00Z",
    })
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 6, 59, tzinfo=timezone.utc)) is False
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 7, 0, tzinfo=timezone.utc)) is True

    service.repository.append_history({
        "id": "auto-three",
        "sync_type": "auto",
        "status": "success",
        "finished_at": "2026-09-25T07:02:00Z",
    })
    assert service.auto_sync_due(now=datetime(2026, 9, 25, 23, 59, tzinfo=timezone.utc)) is False
    assert service.auto_sync_due(now=datetime(2026, 9, 26, 0, 0, tzinfo=timezone.utc)) is True


def test_public_config_marks_test_sign_as_integration_bridge(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        auto_sync_enabled=False,
        auto_sync_interval_seconds=600,
        auto_publish_enabled=False,
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    public = service.public_config()
    assert public["auth_mode"] == "test_sign_bridge"
    assert public["mode"] == "external"
    assert public["auto_sync_enabled"] is True
    assert public["auto_publish_enabled"] is True
    assert public["auto_sync_interval_seconds"] == 600
    assert public["auto_sync_schedule_local_times"] == ["08:00", "12:00", "15:00"]
    assert public["auto_sync_timezone"] == "Asia/Shanghai"

def test_external_training_analysis_requires_choice_for_multiple_methods():
    import pytest

    algorithm = {
        "id": "external-1",
        "name": "抽烟检测",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_active": True,
        "external_analysis_id": "a1",
        "external_analysis_ids": ["a1", "a2"],
        "external_analyses": [
            {"analysis_id": "a1", "analysis_type": "1", "status": "1"},
            {"analysis_id": "a2", "analysis_type": "1", "status": "1"},
        ],
    }
    with pytest.raises(Exception) as missing:
        resolve_external_training_analysis(algorithm, "")
    assert getattr(missing.value, "code", "") == "EXTERNAL_ANALYSIS_REQUIRED"
    assert resolve_external_training_analysis(algorithm, "a2") == "a2"




@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (1, True),
        ("1", True),
        (0, False),
        ("0", False),
        (False, False),
        (True, False),
        ("false", False),
        (2, False),
        ("enabled", False),
        (None, False),
    ],
)
def test_analysis_enabled_requires_exact_status_one(status, expected):
    row = {"status": status} if status is not None else {}
    assert _analysis_is_enabled(row) is expected


@pytest.mark.parametrize(
    ("analysis_type", "expected"),
    [
        (1, True),
        ("1", True),
        (2, False),
        ("2", False),
        (3, False),
        ("3", False),
        ("vision", False),
        ("视觉智能分析", False),
        (None, False),
    ],
)
def test_analysis_visual_requires_exact_analysis_type_one(analysis_type, expected):
    row = {"analysisType": analysis_type} if analysis_type is not None else {"analysisName": "视觉智能分析"}
    assert _analysis_is_visual(row) is expected


def test_analysis_summary_preserves_numeric_zero_status():
    row = {
        "analysisId": "vision-off",
        "analysisType": 1,
        "status": 0,
        "analysisName": "停用视觉分析",
    }

    summary = _analysis_summary(row)

    assert summary["status"] == "0"


def test_external_sync_only_exposes_enabled_visual_analyses_for_training(tmp_path: Path):
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "抽烟检测", "categoryId": "c1"}],
        categories=[{"categoryId": "c1", "categoryName": "行为分析"}],
        analyses_by_product={
            "p1": [
                {"analysisId": "vision-on", "analysisType": 1, "status": 1, "analysisName": "视觉智能分析"},
                {"analysisId": "reserved-on", "analysisType": 2, "status": 1, "analysisName": "预留分析"},
                {"analysisId": "llm-on", "analysisType": 3, "status": 1, "analysisName": "大模型智能分析"},
                {"analysisId": "vision-off", "analysisType": 1, "status": 0, "analysisName": "停用视觉分析"},
            ],
        },
    )

    algorithm = list_algorithms(path)[0]
    assert algorithm["external_analysis_id"] == "vision-on"
    assert algorithm["external_analysis_ids"] == ["vision-on"]
    assert {row["analysis_id"] for row in algorithm["external_analyses"]} == {
        "vision-on", "reserved-on", "llm-on", "vision-off",
    }



def test_external_sync_fails_closed_when_status_or_analysis_type_is_missing(tmp_path: Path):
    path = tmp_path / "algorithms.json"
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "抽烟检测", "categoryId": "c1"}],
        categories=[{"categoryId": "c1", "categoryName": "行为分析"}],
        analyses_by_product={
            "p1": [
                {"analysisId": "missing-status", "analysisType": 1, "analysisName": "视觉智能分析"},
                {"analysisId": "missing-type", "status": 1, "analysisName": "视觉智能分析"},
                {"analysisId": "name-only", "analysisName": "视觉智能分析"},
            ],
        },
    )

    algorithm = list_algorithms(path)[0]
    assert algorithm["external_analysis_id"] == ""
    assert algorithm["external_analysis_ids"] == []

    with pytest.raises(Exception) as missing:
        resolve_external_training_analysis(algorithm, "")
    assert getattr(missing.value, "code", "") == "EXTERNAL_VISUAL_ANALYSIS_MISSING"

def test_external_training_rejects_non_visual_or_disabled_analysis():
    algorithm = {
        "id": "external-1",
        "name": "抽烟检测",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_active": True,
        "external_analysis_id": "vision-on",
        "external_analysis_ids": ["vision-on"],
        "external_analyses": [
            {"analysis_id": "vision-on", "analysis_type": "1", "status": "1"},
            {"analysis_id": "llm-on", "analysis_type": "3", "status": "1"},
            {"analysis_id": "vision-off", "analysis_type": "1", "status": "0"},
        ],
    }

    with pytest.raises(Exception) as llm:
        resolve_external_training_analysis(algorithm, "llm-on")
    assert getattr(llm.value, "code", "") == "EXTERNAL_ANALYSIS_NOT_VISUAL"

    with pytest.raises(Exception) as disabled:
        resolve_external_training_analysis(algorithm, "vision-off")
    assert getattr(disabled.value, "code", "") == "EXTERNAL_ANALYSIS_NOT_VISUAL"

    assert resolve_external_training_analysis(algorithm, "vision-on") == "vision-on"


def test_external_training_fails_closed_when_product_has_no_enabled_visual_analysis():
    algorithm = {
        "id": "external-1",
        "name": "大模型分析产品",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_active": True,
        "external_analysis_id": "",
        "external_analysis_ids": [],
        "external_analyses": [
            {"analysis_id": "llm-on", "analysis_type": "3", "status": "1"},
        ],
    }

    with pytest.raises(Exception) as missing:
        resolve_external_training_analysis(algorithm, "")
    assert getattr(missing.value, "code", "") == "EXTERNAL_VISUAL_ANALYSIS_MISSING"


def test_external_training_rejects_inactive_product():
    import pytest

    algorithm = {
        "id": "external-1",
        "name": "抽烟检测",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_active": False,
        "external_analysis_ids": ["a1"],
    }
    with pytest.raises(Exception) as inactive:
        resolve_external_training_analysis(algorithm, "a1")
    assert getattr(inactive.value, "code", "") == "EXTERNAL_ALGORITHM_INACTIVE"


def test_diagnostics_reports_read_only_master_data_checks(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="ak", access_secret="secret", endpoints=EndpointPayload(),
    ))
    result = service.diagnose()
    assert result["ok"] is True
    assert [row["key"] for row in result["steps"]] == ["auth", "categories", "products", "compute_platforms", "analysis", "analysis_detail", "versions", "weights"]



def test_draft_connection_test_does_not_persist_credentials_or_url(tmp_path: Path):
    memory = MemorySecretStore()
    captured = []

    class CapturingClient(FakeChangLianClient):
        def __init__(self, **kwargs):
            captured.append(dict(kwargs))

    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=CapturingClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://saved.example",
        access_key="saved-ak", access_secret="saved-secret", endpoints=EndpointPayload(),
    ))
    draft = ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://draft.example",
        access_key="draft-ak", access_secret="draft-secret", endpoints=EndpointPayload(),
    )

    result = service.test_connection(draft)

    assert result["ok"] is True
    assert result["base_url"] == "https://draft.example"
    assert [row["key"] for row in result["steps"]] == ["auth", "categories", "products", "compute_platforms", "analysis", "analysis_detail", "versions", "weights"]
    assert "draft-secret" not in str(result)
    assert service.repository.config()["base_url"] == "https://saved.example"
    ref = service.repository.config()["credential_ref"]
    stored = service._credential_store().get(ref)
    assert stored == {"access_key_id": "saved-ak", "access_secret": "saved-secret"}
    assert captured[-1]["access_key"] == "draft-ak"
    assert captured[-1]["access_secret"] == "draft-secret"


def test_draft_connection_blank_secret_reuses_saved_secret_without_exposing_it(tmp_path: Path):
    memory = MemorySecretStore()
    captured = []

    class CapturingClient(FakeChangLianClient):
        def __init__(self, **kwargs):
            captured.append(dict(kwargs))

    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=CapturingClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://saved.example",
        access_key="saved-ak", access_secret="saved-secret", endpoints=EndpointPayload(),
    ))
    draft = ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://saved.example",
        access_key=None, access_secret=None, endpoints=EndpointPayload(),
    )

    result = service.test_connection(draft)

    assert result["ok"] is True
    assert captured[-1]["access_key"] == "saved-ak"
    assert captured[-1]["access_secret"] == "saved-secret"
    assert "saved-secret" not in str(result)



class MissingProductIdClient(FakeChangLianClient):
    def products(self, **_filters):
        return {"data": [{"productName": "缺少 Product ID", "categoryId": "c1"}]}


class MissingAnalysisIdClient(FakeChangLianClient):
    def analyses(self, product_id):
        assert product_id == "p1"
        return {"data": [{"analysisName": "缺少 Analysis ID"}]}


class MissingComputePlatformIdClient(FakeChangLianClient):
    def compute_platforms(self):
        return {"data": [{"computePlatformName": "缺少 Compute Platform ID"}]}


def _configured_external_service(tmp_path: Path, client_factory):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=client_factory,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    return service


def test_connection_fails_when_product_records_have_no_business_id(tmp_path: Path):
    service = _configured_external_service(tmp_path, MissingProductIdClient)

    result = service.test_connection()

    assert result["ok"] is False
    products = next(row for row in result["steps"] if row["key"] == "products")
    assert products["status"] == "failed"
    assert "正式业务 ID" in products["detail"]
    analysis = next(row for row in result["steps"] if row["key"] == "analysis")
    assert analysis["status"] == "skipped"


def test_sync_fails_closed_when_product_id_is_missing(tmp_path: Path):
    service = _configured_external_service(tmp_path, MissingProductIdClient)
    algorithms_path = tmp_path / "project-product-id" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    with pytest.raises(Exception) as error:
        service.sync(project_id="p-product-id", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_PRODUCT_RESPONSE_INVALID"
    assert list_algorithms(algorithms_path) == []
    assert service.repository.cache().get("provider") is None
    assert service.repository.history()[0]["status"] == "failed"


def test_sync_fails_closed_when_analysis_id_is_missing(tmp_path: Path):
    service = _configured_external_service(tmp_path, MissingAnalysisIdClient)
    algorithms_path = tmp_path / "project-analysis-id" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    with pytest.raises(Exception) as error:
        service.sync(project_id="p-analysis-id", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_ANALYSIS_ID_MISSING"
    assert list_algorithms(algorithms_path) == []
    assert service.repository.cache().get("provider") is None
    assert service.repository.history()[0]["status"] == "failed"


def test_sync_fails_closed_when_compute_platform_id_is_missing(tmp_path: Path):
    service = _configured_external_service(tmp_path, MissingComputePlatformIdClient)
    algorithms_path = tmp_path / "project-compute-id" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    with pytest.raises(Exception) as error:
        service.sync(project_id="p-compute-id", algorithms_path=algorithms_path)

    assert getattr(error.value, "code", "") == "EXTERNAL_COMPUTE_PLATFORM_ID_MISSING"
    assert list_algorithms(algorithms_path) == []
    assert service.repository.cache().get("provider") is None
    assert service.repository.history()[0]["status"] == "failed"



def test_readiness_blocks_until_saved_synced_and_project_algorithm_exists(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    algorithms_path = tmp_path / "project-ready" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    before = service.readiness(algorithms_path=algorithms_path)
    assert before["ready"] is False
    assert before["human_login_required"] is False
    assert before["auth_type"] == "application_credentials"
    assert before["scope"] == "master_data_training"
    assert "external_mode" in before["blocking_keys"]
    assert "credentials" in before["blocking_keys"]
    assert "products" in before["blocking_keys"]
    human = next(row for row in before["checks"] if row["key"] == "human_login")
    assert human["status"] == "not_required"
    assert "AccessKey / AccessSecret" in human["detail"]

    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    service.sync(project_id="p-ready", algorithms_path=algorithms_path)

    after = service.readiness(algorithms_path=algorithms_path)
    assert after["ready"] is True
    assert after["blocking_keys"] == []
    assert next(row for row in after["checks"] if row["key"] == "categories")["count"] == 1
    assert next(row for row in after["checks"] if row["key"] == "products")["count"] == 1
    assert next(row for row in after["checks"] if row["key"] == "analyses")["count"] == 1
    assert next(row for row in after["checks"] if row["key"] == "trainable_analyses")["count"] == 1
    assert next(row for row in after["checks"] if row["key"] == "compute_platforms")["count"] == 1
    project = next(row for row in after["checks"] if row["key"] == "project_algorithms")
    assert project["status"] == "ready"
    assert project["count"] == 1


def test_readiness_does_not_treat_inactive_external_algorithm_as_trainable(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    algorithms_path = tmp_path / "project-inactive" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [{
        "id": "external-inactive",
        "name": "已下架算法",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_product_id": "p-old",
        "external_active": False,
        "versions": [],
    }])
    service.repository.save_cache({
        "provider": "changlian",
        "synced_at": "2026-09-19T12:00:00Z",
        "categories": [{"categoryId": "c1"}],
        "products": [{"productId": "p1"}],
        "analyses_by_product": {"p1": [{"analysisId": "a1", "analysisType": 1, "status": 1}]},
        "compute_platforms": [{"computePlatformId": "cp1"}],
    })
    service.repository.append_history({
        "id": "sync-ready",
        "sync_type": "manual",
        "status": "success",
        "finished_at": "2026-09-19T12:00:00Z",
    })

    readiness = service.readiness(algorithms_path=algorithms_path)
    project = next(row for row in readiness["checks"] if row["key"] == "project_algorithms")
    assert project["status"] == "blocked"
    assert project["count"] == 0
    assert readiness["ready"] is False


def test_v12_training_entry_defers_external_preflight_to_durable_prepare():
    root = Path(__file__).resolve().parents[2]
    source = (root / "platform_core" / "training_create_api.py").read_text(encoding="utf-8")
    start = source.index("def start_training(")
    end = source.index("def build_training_create_router", start)
    block = source[start:end]

    split_gate = "if not payload.split_mode:"
    enqueue = "return dependencies.enqueue("

    for marker in (split_gate, enqueue):
        assert marker in block
    assert block.index(split_gate) < block.index(enqueue)
    assert 'dependencies.actor_resolver(request, project_id)["actor_id"]' in block
    assert "project_id, payload, review_actor_id=review_actor_id" in block
    assert "_refresh_external_training_algorithm(" not in block
    assert "assert_external_algorithm_master_data_current(" not in block
    assert "resolve_external_training_analysis(" not in block


def test_training_create_has_one_external_truth_owner_plus_compatibility_delegate():
    root = Path(__file__).resolve().parents[2]
    source = (root / "app.py").read_text(encoding="utf-8")
    module = (root / "platform_core" / "training_create_api.py").read_text(encoding="utf-8")

    enqueue_start = source.index("def _ensure_training_prepare_child(")
    enqueue_end = source.index("def check_ultralytics_train_runtime", enqueue_start)
    enqueue_block = source[enqueue_start:enqueue_end]
    # The frozen creation payload now lives in the training-create service; app.py
    # keeps returning the same PREPARING state on the creation response.
    service_source = (root / "platform_core" / "training_create_service.py").read_text(
        encoding="utf-8"
    )
    assert '"training_input_state": "PREPARING"' in service_source
    assert '"training_input_state": "PREPARING"' in enqueue_block
    # Deterministic child creation is owned by the isolated prepare helper;
    # the HTTP entrypoint intentionally delegates and must not duplicate it.
    prepare_child = (Path(__file__).resolve().parents[2] / "platform_core" / "training_prepare_child.py").read_text(encoding="utf-8")
    assert "ensure_training_prepare_child(" in enqueue_block
    assert "TaskKind.TRAINING_PREPARE" in prepare_child
    assert "with FileLock(str(locks_dir / f\"{task_id}.lock\"), timeout=30)" in enqueue_block
    assert "_enqueue_explicit_training_locked(" in enqueue_block
    assert "project_id, payload, task_id, review_actor_id=review_actor_id" in enqueue_block
    assert "_refresh_external_training_algorithm(" not in enqueue_block
    assert "assert_external_algorithm_master_data_current(" not in enqueue_block
    assert "resolve_external_training_analysis(" not in enqueue_block

    # The creation domain moved to platform_core.training_create_api: app.py no
    # longer defines either URL and registers both through one builder.
    assert '@app.post("/api/v12/projects/{project_id}/train/start"' not in source
    assert '@app.post("/api/projects/{project_id}/train/start")' not in source
    assert "app.include_router(build_training_create_router(" in source

    v12_start = module.index("def build_training_create_router")
    v12_block = module[v12_start:]
    assert '"/api/v12/projects/{project_id}/train/start", name="v12_start_train"' in v12_block
    assert '"/api/projects/{project_id}/train/start"' in v12_block
    assert "return start_training(project_id, payload, dependencies=dependencies)" in v12_block
    assert "_refresh_external_training_algorithm(" not in module
    assert "assert_external_algorithm_master_data_current(" not in module
    assert "resolve_external_training_analysis(" not in module

    prepare = (
        Path(__file__).resolve().parents[2] / "platform_core" / "remote_training_tasks.py"
    ).read_text(encoding="utf-8")
    owner_start = prepare.index("class TrainingPrepareHandler:")
    owner_block = prepare[owner_start:]
    assert "service.training_preflight(" in owner_block
    assert "assert_external_algorithm_master_data_current(self.data_dir, algorithm)" in owner_block
    assert "resolve_external_training_analysis(" in owner_block
    assert "activate_prepared_training(" in owner_block


class DetailOverridesSummaryClient(FakeChangLianClient):
    def analyses(self, product_id):
        assert product_id == "p1"
        return {"data": [{"analysisId": "a1", "analysisName": "视觉智能分析", "analysisType": 1, "status": 1}]}

    def analysis_info(self, analysis_id):
        assert analysis_id == "a1"
        return {"data": {
            "analysisId": "a1", "productId": "p1",
            "analysisName": "视觉智能分析", "analysisType": 1, "status": 0,
        }}


class DetailCompletesSummaryClient(FakeChangLianClient):
    def analyses(self, product_id):
        assert product_id == "p1"
        return {"data": [{"analysisId": "a1", "analysisName": "视觉智能分析"}]}

    def analysis_info(self, analysis_id):
        assert analysis_id == "a1"
        return {"data": {
            "analysisId": "a1", "productId": "p1",
            "analysisName": "视觉智能分析", "analysisType": 1, "status": 1,
        }}


class IncompleteAnalysisDetailClient(FakeChangLianClient):
    def analysis_info(self, analysis_id):
        assert analysis_id == "a1"
        return {"data": {
            "analysisId": "a1", "productId": "p1",
            "analysisName": "视觉智能分析", "analysisType": 1,
        }}


def test_sync_uses_analysis_get_info_as_authoritative_training_truth(tmp_path: Path):
    service = _configured_external_service(tmp_path, DetailOverridesSummaryClient)
    algorithms_path = tmp_path / "detail-truth" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(project_id="p-detail-off", algorithms_path=algorithms_path)

    assert result["ok"] is True
    algorithm = list_algorithms(algorithms_path)[0]
    assert algorithm["external_analysis_ids"] == []
    assert algorithm["external_analyses"][0]["status"] == "0"


def test_sync_can_train_when_get_info_proves_enabled_visual_analysis(tmp_path: Path):
    service = _configured_external_service(tmp_path, DetailCompletesSummaryClient)
    algorithms_path = tmp_path / "detail-complete" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(project_id="p-detail-on", algorithms_path=algorithms_path)

    assert result["ok"] is True
    algorithm = list_algorithms(algorithms_path)[0]
    assert algorithm["external_analysis_ids"] == ["a1"]
    assert algorithm["external_analyses"][0]["analysis_type"] == "1"
    assert algorithm["external_analyses"][0]["status"] == "1"


def test_sync_fails_closed_when_analysis_get_info_omits_status(tmp_path: Path):
    service = _configured_external_service(tmp_path, IncompleteAnalysisDetailClient)
    algorithms_path = tmp_path / "detail-incomplete" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    with pytest.raises(PlatformError) as error:
        service.sync(project_id="p-detail-incomplete", algorithms_path=algorithms_path)

    assert error.value.code == "EXTERNAL_ANALYSIS_DETAIL_INCOMPLETE"


def test_connection_fails_when_analysis_detail_contract_is_incomplete(tmp_path: Path):
    service = _configured_external_service(tmp_path, IncompleteAnalysisDetailClient)

    result = service.test_connection()

    assert result["ok"] is False
    detail = next(row for row in result["steps"] if row["key"] == "analysis_detail")
    assert detail["status"] == "failed"
    assert "status" in detail["detail"]


def test_readiness_blocks_training_when_all_synced_analyses_are_non_trainable(tmp_path: Path):
    memory = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=tmp_path,
        secret_store_factory=lambda: memory,
        client_factory=FakeChangLianClient,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external",
        provider="changlian",
        base_url="https://changlian.example",
        access_key="ak",
        access_secret="secret",
        endpoints=EndpointPayload(),
    ))
    algorithms_path = tmp_path / "project-non-trainable" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [{
        "id": "external-non-trainable",
        "name": "大模型分析算法",
        "source_type": SOURCE_EXTERNAL,
        "provider_type": PROVIDER_CHANGLIAN,
        "external_product_id": "p1",
        "external_active": True,
        "external_master_data_digest": "digest-current",
        "external_analyses": [{
            "analysis_id": "a1",
            "analysis_type": "3",
            "status": "1",
        }],
        "versions": [],
    }])
    service.repository.save_cache({
        "provider": "changlian",
        "synced_at": "2026-09-20T12:00:00Z",
        "master_data_digest": "digest-current",
        "categories": [{"categoryId": "c1"}],
        "products": [{"productId": "p1"}],
        "analyses_by_product": {
            "p1": [{"analysisId": "a1", "analysisType": 3, "status": 1}],
        },
        "compute_platforms": [{"computePlatformId": "cp1"}],
    })
    service.repository.append_history({
        "id": "sync-ready-non-trainable",
        "sync_type": "manual",
        "status": "success",
        "finished_at": "2026-09-20T12:00:00Z",
    })

    readiness = service.readiness(algorithms_path=algorithms_path)

    trainable = next(row for row in readiness["checks"] if row["key"] == "trainable_analyses")
    project = next(row for row in readiness["checks"] if row["key"] == "project_algorithms")
    assert trainable["status"] == "blocked"
    assert trainable["count"] == 0
    assert project["status"] == "blocked"
    assert project["count"] == 0
    assert "trainable_analyses" in readiness["blocking_keys"]
    assert readiness["ready"] is False



def test_training_preflight_rechecks_changlian_and_blocks_non_visual_change(tmp_path: Path):
    state = {"analysis_id": "a1", "analysis_type": 1, "analysis_status": 1, "product_status": 1}

    class MutableTrainingPreflightClient(FakeChangLianClient):
        def products(self, **_filters):
            return {"data": [{
                "productId": "p1", "productName": "抽烟检测", "categoryId": "c1",
                "status": state["product_status"], "productType": 3,
            }]}

        def product_info(self, product_id):
            assert product_id == "p1"
            return {"data": {
                "productId": "p1", "productName": "抽烟检测", "categoryId": "c1",
                "status": state["product_status"], "productType": 3,
            }}

        def analyses(self, product_id):
            assert product_id == "p1"
            return {"data": [{
                "analysisId": state["analysis_id"],
                "analysisName": "当前分析方式",
                "analysisType": state["analysis_type"],
                "status": state["analysis_status"],
            }]}

        def analysis_info(self, analysis_id):
            assert analysis_id == state["analysis_id"]
            return {"data": {
                "analysisId": state["analysis_id"],
                "productId": "p1",
                "analysisName": "当前分析方式",
                "analysisType": state["analysis_type"],
                "status": state["analysis_status"],
            }}

    service = _configured_external_service(tmp_path, MutableTrainingPreflightClient)
    algorithms_path = tmp_path / "preflight-nonvisual" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="preflight-nonvisual", algorithms_path=algorithms_path)
    algorithm = list_algorithms(algorithms_path)[0]

    state["analysis_type"] = 2

    with pytest.raises(PlatformError) as blocked:
        service.training_preflight(
            project_id="preflight-nonvisual",
            algorithms_path=algorithms_path,
            algorithm_id=algorithm["id"],
        )

    assert blocked.value.code == "EXTERNAL_VISUAL_ANALYSIS_REQUIRED"
    assert blocked.value.status_code == 409
    assert "status=1" in blocked.value.solution
    assert "analysisType=1" in blocked.value.solution


def test_training_preflight_reports_drift_without_full_sync_or_mutating_algorithms(tmp_path: Path, monkeypatch):
    state = {"analysis_id": "a1"}

    class MutableVisualTrainingPreflightClient(FakeChangLianClient):
        def product_info(self, product_id):
            assert product_id == "p1"
            return {"data": {
                "productId": "p1", "productName": "抽烟检测", "categoryId": "c1",
                "status": 1, "productType": 3,
            }}

        def analyses(self, product_id):
            assert product_id == "p1"
            return {"data": [{
                "analysisId": state["analysis_id"],
                "analysisName": f"视觉方式-{state['analysis_id']}",
                "analysisType": 1,
                "status": 1,
            }]}

        def analysis_info(self, analysis_id):
            assert analysis_id == state["analysis_id"]
            return {"data": {
                "analysisId": state["analysis_id"],
                "productId": "p1",
                "analysisName": f"视觉方式-{state['analysis_id']}",
                "analysisType": 1,
                "status": 1,
            }}

    service = _configured_external_service(tmp_path, MutableVisualTrainingPreflightClient)
    algorithms_path = tmp_path / "preflight-drift" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="preflight-drift", algorithms_path=algorithms_path)
    before = list_algorithms(algorithms_path)[0]
    assert before["external_analysis_ids"] == ["a1"]

    state["analysis_id"] = "a2"
    monkeypatch.setattr(service, "sync", lambda **kwargs: pytest.fail("preflight must never trigger a full sync"))
    before_revision = AlgorithmSqlStore(algorithms_path).revision()
    with pytest.raises(PlatformError) as blocked:
        service.training_preflight(
            project_id="preflight-drift",
            algorithms_path=algorithms_path,
            algorithm_id=before["id"],
        )

    assert blocked.value.code == "EXTERNAL_ALGORITHM_SYNC_REQUIRED"
    assert blocked.value.status_code == 409
    assert "同步" in blocked.value.solution
    assert AlgorithmSqlStore(algorithms_path).revision() == before_revision
    current = list_algorithms(algorithms_path)[0]
    assert current["id"] == before["id"]
    assert current["external_analysis_ids"] == ["a1"]
    assert current["external_analysis_id"] == "a1"


def test_training_preflight_allows_metadata_drift_and_added_visual_analysis_without_sync(tmp_path: Path, monkeypatch):
    state = {"name": "抽烟检测", "category": "c1", "code": "", "extra_visual": False}

    class MetadataDriftClient(FakeChangLianClient):
        def product_info(self, product_id):
            return {"data": {
                "productId": product_id, "productName": state["name"],
                "categoryId": state["category"], "productCode": state["code"], "status": 1,
            }}

        def analyses(self, product_id):
            rows = [{"analysisId": "a1", "analysisType": 1, "status": 1}]
            if state["extra_visual"]:
                rows.append({"analysisId": "a2", "analysisType": 1, "status": 1})
            return {"data": rows}

        def analysis_info(self, analysis_id):
            return {"data": {
                "analysisId": analysis_id, "productId": "p1", "analysisType": 1, "status": 1,
            }}

    service = _configured_external_service(tmp_path, MetadataDriftClient)
    algorithms_path = tmp_path / "metadata-drift" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="metadata-drift", algorithms_path=algorithms_path)
    original = list_algorithms(algorithms_path)[0]
    revision = AlgorithmSqlStore(algorithms_path).revision()
    state.update(name="抽烟检测（新）", category="c2", code="NEW-CODE", extra_visual=True)
    monkeypatch.setattr(service, "sync", lambda **kwargs: pytest.fail("GET preflight must be read-only"))

    result = service.training_preflight(
        project_id="metadata-drift", algorithms_path=algorithms_path, algorithm_id=original["id"],
    )

    assert result["ready"] is True
    assert result["refreshed"] is False
    assert result["drift_detected"] is True
    assert set(result["drift_fields"]) == {"name", "code", "category", "analyses"}
    assert set(result["trainable_analysis_ids"]) == {"a1", "a2"}
    assert result["algorithm"]["id"] == original["id"]
    assert result["algorithm"]["external_analysis_ids"] == ["a1"]
    assert AlgorithmSqlStore(algorithms_path).revision() == revision


def test_training_preflight_fails_closed_if_one_of_existing_visual_analyses_is_revoked(tmp_path: Path):
    state = {"a1_enabled": True}

    class RevokedVisualClient(FakeChangLianClient):
        def analyses(self, product_id):
            return {"data": [
                {"analysisId": "a1", "analysisType": 1, "status": int(state["a1_enabled"])},
                {"analysisId": "a2", "analysisType": 1, "status": 1},
            ]}

        def analysis_info(self, analysis_id):
            return {"data": {
                "analysisId": analysis_id, "productId": "p1", "analysisType": 1,
                "status": int(state["a1_enabled"]) if analysis_id == "a1" else 1,
            }}

    service = _configured_external_service(tmp_path, RevokedVisualClient)
    algorithms_path = tmp_path / "revoked-visual" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="revoked-visual", algorithms_path=algorithms_path)
    algorithm = list_algorithms(algorithms_path)[0]
    assert set(algorithm["external_analysis_ids"]) == {"a1", "a2"}
    state["a1_enabled"] = False

    with pytest.raises(PlatformError) as blocked:
        service.training_preflight(
            project_id="revoked-visual", algorithms_path=algorithms_path, algorithm_id=algorithm["id"],
        )
    assert blocked.value.code == "EXTERNAL_ALGORITHM_SYNC_REQUIRED"


def test_training_preflight_enforces_remote_time_budget_without_sync(tmp_path: Path, monkeypatch):
    class SlowVisualClient(FakeChangLianClient):
        def analyses(self, product_id):
            time.sleep(0.025)
            return super().analyses(product_id)

    service = _configured_external_service(tmp_path, SlowVisualClient)
    algorithms_path = tmp_path / "slow-visual" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="slow-visual", algorithms_path=algorithms_path)
    algorithm = list_algorithms(algorithms_path)[0]
    monkeypatch.setattr("platform_core.external_algorithm_platform.EXTERNAL_TRAINING_PREFLIGHT_BUDGET_SECONDS", 0.005)
    with pytest.raises(PlatformError) as timeout:
        service.training_preflight(
            project_id="slow-visual", algorithms_path=algorithms_path, algorithm_id=algorithm["id"],
        )
    assert timeout.value.code == "EXTERNAL_TRAINING_PREFLIGHT_TIMEOUT"
    assert timeout.value.status_code == 503


def test_training_preflight_blocks_remote_product_that_was_disabled_after_sync(tmp_path: Path):
    state = {"product_status": 1}

    class DisabledAfterSyncClient(FakeChangLianClient):
        def products(self, **_filters):
            return {"data": [{
                "productId": "p1", "productName": "抽烟检测", "categoryId": "c1",
                "status": state["product_status"], "productType": 3,
            }]}

        def product_info(self, product_id):
            assert product_id == "p1"
            return {"data": {
                "productId": "p1", "productName": "抽烟检测", "categoryId": "c1",
                "status": state["product_status"], "productType": 3,
            }}

    service = _configured_external_service(tmp_path, DisabledAfterSyncClient)
    algorithms_path = tmp_path / "preflight-disabled" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    service.sync(project_id="preflight-disabled", algorithms_path=algorithms_path)
    algorithm = list_algorithms(algorithms_path)[0]

    state["product_status"] = 0
    with pytest.raises(PlatformError) as blocked:
        service.training_preflight(
            project_id="preflight-disabled",
            algorithms_path=algorithms_path,
            algorithm_id=algorithm["id"],
        )

    assert blocked.value.code == "EXTERNAL_ALGORITHM_INACTIVE"
    assert blocked.value.status_code == 409



class _DeferredSyncThread:
    instances = []

    def __init__(self, *, target, name, daemon):
        self.target = target
        self.name = name
        self.daemon = daemon
        self.started = False
        type(self).instances.append(self)

    def start(self):
        self.started = True

    def run(self):
        assert self.started is True
        self.target()


def test_manual_sync_operation_is_durable_reused_and_finishes_through_canonical_sync(tmp_path: Path):
    _DeferredSyncThread.instances.clear()
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    service.thread_factory = _DeferredSyncThread
    algorithms_path = tmp_path / "operation-project" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    first = service.start_sync(
        project_id="operation-project",
        algorithms_path=algorithms_path,
        sync_type="manual",
    )
    second = service.start_sync(
        project_id="operation-project",
        algorithms_path=algorithms_path,
        sync_type="manual",
    )

    assert first["accepted"] is True
    assert second["accepted"] is False
    assert first["operation"]["operation_id"] == second["operation"]["operation_id"]
    assert first["operation"]["status"] == "queued"
    assert first["operation"]["trigger_source"] == "manual"
    assert len(_DeferredSyncThread.instances) == 1

    _DeferredSyncThread.instances[0].run()

    operation = service.current_sync_operation("operation-project")
    assert operation["status"] == "success"
    assert operation["current_phase"] == "completed"
    assert operation["processed_products"] == 1
    assert operation["total_products"] == 1
    assert operation["success_count"] == 1
    assert operation["error_count"] == 0
    assert operation["counts"]["products"] == 1
    assert operation["counts"]["added"] == 1
    assert service.repository.history()[0]["operation_id"] == operation["operation_id"]
    assert list_algorithms(algorithms_path)[0]["external_product_id"] == "p1"


def test_sync_operation_cas_prevents_old_operation_from_overwriting_newer_one(tmp_path: Path):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    first = service._new_sync_operation("cas-project", "manual")
    claimed, _ = service.repository.claim_sync_operation("cas-project", first)
    assert claimed is True

    service.repository.update_sync_operation(
        "cas-project",
        first["operation_id"],
        {"status": "success", "current_phase": "completed"},
    )
    second = service._new_sync_operation("cas-project", "auto")
    claimed, second_current = service.repository.claim_sync_operation("cas-project", second)
    assert claimed is True

    returned = service.repository.update_sync_operation(
        "cas-project",
        first["operation_id"],
        {"status": "failed", "current_phase": "failed"},
    )

    assert returned["operation_id"] == second_current["operation_id"]
    assert service.repository.sync_operation("cas-project")["operation_id"] == second_current["operation_id"]
    assert service.repository.sync_operation("cas-project")["status"] == "queued"


def test_sync_operation_exposes_real_product_phase_counters_during_fetch(tmp_path: Path):
    observed = []
    state = {}

    class ObservedClient(FakeChangLianClient):
        def analyses(self, product_id):
            observed.append(dict(state["service"].repository.sync_operation("phase-project")))
            return super().analyses(product_id)

    service = _configured_external_service(tmp_path, ObservedClient)
    state["service"] = service
    algorithms_path = tmp_path / "phase-project" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    service.sync(project_id="phase-project", algorithms_path=algorithms_path, sync_type="auto")

    assert observed
    current = observed[0]
    assert current["status"] == "running"
    assert current["current_phase"] == "fetch_analyses"
    assert current["processed_products"] == 0
    assert current["total_products"] == 1
    final = service.current_sync_operation("phase-project")
    assert final["processed_products"] == 1
    assert final["last_request_duration_ms"] >= 0


def test_external_sync_router_uses_background_operation_owner():
    source = (Path(__file__).resolve().parents[2] / "platform_core" / "external_algorithm_platform.py").read_text(encoding="utf-8")
    route_start = source.index('@router.post("/sync")')
    route_end = source.index('@router.get("/sync-history")', route_start)
    block = source[route_start:route_end]

    assert "service.start_sync(" in block
    assert '@router.get("/sync-operation")' in block
    assert "service.current_sync_operation(project_id)" in block
    assert "service.sync(" not in block



class BulkAnalysisListClient(FakeChangLianClient):
    analyses_calls = 0
    analysis_list_all_calls = 0
    detail_calls = []

    def products(self, **_filters):
        return {"data": [
            {"productId": "p1", "productName": "抽烟检测", "categoryId": "c1", "status": 1, "productType": 3},
            {"productId": "p2", "productName": "打电话检测", "categoryId": "c1", "status": 1, "productType": 3},
        ]}

    def analysis_list_all(self, **_filters):
        type(self).analysis_list_all_calls += 1
        return {"data": [
            {"analysisId": "a1", "productId": "p1", "analysisName": "抽烟视觉分析", "analysisType": 1, "status": 1},
            {"analysisId": "a2", "productId": "p2", "analysisName": "打电话视觉分析", "analysisType": 1, "status": 1},
        ]}

    def analyses(self, product_id):
        type(self).analyses_calls += 1
        raise AssertionError(f"listAll 可完整分组时不应再调用 listByProduct: {product_id}")

    def analysis_info(self, analysis_id):
        type(self).detail_calls.append(str(analysis_id))
        mapping = {
            "a1": {"productId": "p1", "analysisName": "抽烟视觉分析"},
            "a2": {"productId": "p2", "analysisName": "打电话视觉分析"},
        }
        row = mapping[str(analysis_id)]
        return {"data": {
            "analysisId": str(analysis_id),
            "productId": row["productId"],
            "analysisName": row["analysisName"],
            "analysisType": 1,
            "status": 1,
        }}


def test_sync_uses_analysis_list_all_once_and_keeps_detail_truth_per_analysis(tmp_path: Path):
    BulkAnalysisListClient.analyses_calls = 0
    BulkAnalysisListClient.analysis_list_all_calls = 0
    BulkAnalysisListClient.detail_calls = []
    service = _configured_external_service(tmp_path, BulkAnalysisListClient)
    algorithms_path = tmp_path / "bulk-analysis-index" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(
        project_id="bulk-analysis-index",
        algorithms_path=algorithms_path,
        sync_type="manual",
    )

    assert result["ok"] is True
    assert BulkAnalysisListClient.analysis_list_all_calls == 1
    assert BulkAnalysisListClient.analyses_calls == 0
    assert BulkAnalysisListClient.detail_calls == ["a1", "a2"]
    operation = service.current_sync_operation("bulk-analysis-index")
    assert operation["analysis_list_source"] == "list_all"
    assert operation["processed_products"] == 2
    assert operation["total_products"] == 2
    rows = sorted(list_algorithms(algorithms_path), key=lambda row: row["external_product_id"])
    assert [row["external_product_id"] for row in rows] == ["p1", "p2"]
    assert [row["external_analysis_ids"] for row in rows] == [["a1"], ["a2"]]


class BulkAnalysisFallbackClient(FakeChangLianClient):
    analysis_list_all_calls = 0
    analyses_calls = 0

    def analysis_list_all(self, **_filters):
        type(self).analysis_list_all_calls += 1
        return {"data": [{
            "analysisId": "a1",
            "analysisName": "视觉智能分析",
            "analysisType": 1,
            "status": 1,
        }]}

    def analyses(self, product_id):
        type(self).analyses_calls += 1
        return super().analyses(product_id)


def test_sync_falls_back_to_list_by_product_when_list_all_cannot_prove_product_ownership(tmp_path: Path):
    BulkAnalysisFallbackClient.analysis_list_all_calls = 0
    BulkAnalysisFallbackClient.analyses_calls = 0
    service = _configured_external_service(tmp_path, BulkAnalysisFallbackClient)
    algorithms_path = tmp_path / "bulk-analysis-fallback" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(
        project_id="bulk-analysis-fallback",
        algorithms_path=algorithms_path,
        sync_type="manual",
    )

    assert result["ok"] is True
    assert BulkAnalysisFallbackClient.analysis_list_all_calls == 1
    assert BulkAnalysisFallbackClient.analyses_calls == 1
    operation = service.current_sync_operation("bulk-analysis-fallback")
    assert operation["analysis_list_source"] == "per_product_fallback"
    assert "productId" in operation["analysis_list_fallback_reason"]


class BulkSummaryEnabledButDetailDisabledClient(FakeChangLianClient):
    def analysis_list_all(self, **_filters):
        return {"data": [{
            "analysisId": "a1",
            "productId": "p1",
            "analysisName": "视觉智能分析",
            "analysisType": 1,
            "status": 1,
        }]}

    def analyses(self, product_id):
        raise AssertionError("优化路径不应查询 listByProduct")

    def analysis_info(self, analysis_id):
        assert analysis_id == "a1"
        return {"data": {
            "analysisId": "a1",
            "productId": "p1",
            "analysisName": "视觉智能分析",
            "analysisType": 1,
            "status": 0,
        }}


def test_bulk_analysis_index_never_overrides_authoritative_detail_training_status(tmp_path: Path):
    service = _configured_external_service(tmp_path, BulkSummaryEnabledButDetailDisabledClient)
    algorithms_path = tmp_path / "bulk-detail-truth" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])

    result = service.sync(
        project_id="bulk-detail-truth",
        algorithms_path=algorithms_path,
        sync_type="manual",
    )

    assert result["ok"] is True
    algorithm = list_algorithms(algorithms_path)[0]
    assert algorithm["external_analysis_ids"] == []
    assert algorithm["external_analyses"][0]["status"] == "0"
    assert service.current_sync_operation("bulk-detail-truth")["analysis_list_source"] == "list_all"


def test_weight_new_dto_fields_preserve_null_versus_explicit_empty_tags():
    from platform_core.external_algorithm_platform import ChangLianWeightMutationPayload
    full = ChangLianWeightMutationPayload(
        algoVersionId=501, computePlatformId=91, imageWidth=800, imageHeight=640,
        yoloVersion="YOLOv11n", fileSize=14567890, fileSha256="a" * 64,
        tags=["smoke", "fire"],
    )
    payload = full.model_dump(exclude_none=True)
    assert payload["imageWidth"] == 800
    assert payload["imageHeight"] == 640
    assert payload["fileSize"] == 14567890
    assert payload["fileSha256"] == "a" * 64
    assert payload["tags"] == ["smoke", "fire"]
    assert "tags" not in ChangLianWeightMutationPayload(algoVersionId=501).model_dump(exclude_none=True)
    assert ChangLianWeightMutationPayload(algoVersionId=501, tags=[]).model_dump(exclude_none=True)["tags"] == []

    session = MutationSession()
    client = _authenticated_mutation_client(session)
    client.weight_create(payload)
    _, url, kwargs = session.calls[-1]
    assert url.endswith("/internal/algorithm/algorithm-weight/add")
    assert kwargs["json"]["imageWidth"] == 800
    assert kwargs["json"]["tags"] == ["smoke", "fire"]
    # The fake mutation session only implements the add endpoint.
    # Both add/edit share the same serializer; [] must remain explicit.
    from platform_core.external_algorithm_platform import _dump_weight_payload
    assert _dump_weight_payload({"weightId": 71, "algoVersionId": 501, "tags": []})["tags"] == []


def test_weight_dto_rejects_bad_yolo_model_name_and_zero_file_size():
    from pydantic import ValidationError
    from platform_core.external_algorithm_platform import ChangLianWeightMutationPayload
    for invalid in ("v11", "ultralytics", "best.pt", "YOLOv11", "yolov11n"):
        with pytest.raises(ValidationError):
            ChangLianWeightMutationPayload(algoVersionId=501, yoloVersion=invalid)
    with pytest.raises(ValidationError):
        ChangLianWeightMutationPayload(algoVersionId=501, fileSize=0)
    assert ChangLianWeightMutationPayload(
        algoVersionId=501, yoloVersion="YOLOv11n", fileSize=123
    ).yoloVersion == "YOLOv11n"


def test_changlian_weight_add_and_edit_wire_payloads_preserve_metadata_semantics():
    session = MutationSession()
    client = _authenticated_mutation_client(session)
    added = {
        "algoVersionId": 501, "computePlatformId": 91,
        "fileName": "model.rknn", "filePath": "https://models.example/model.rknn",
        "chipCode": "RK3568", "imageWidth": 640, "imageHeight": 800,
        "yoloVersion": "YOLOv11n", "fileSize": 14567890,
        "fileSha256": "b" * 64, "tags": ["smoke", "fire"],
    }
    assert client.weight_create(added)["data"] == 701
    _, path, kwargs = session.calls[-1]
    assert path.endswith("/internal/algorithm/algorithm-weight/add")
    assert kwargs["json"] == added
    assert "weightId" not in kwargs["json"]

    assert client.weight_edit({"weightId": 701, "algoVersionId": 501, "tags": []})["code"] == 200
    _, path, kwargs = session.calls[-1]
    assert path.endswith("/internal/algorithm/algorithm-weight/edit")
    assert kwargs["json"] == {"weightId": 701, "algoVersionId": 501, "tags": []}
    client.weight_edit({"weightId": 701, "tags": None})
    assert session.calls[-1][2]["json"] == {"weightId": 701}


def test_weight_dto_rejects_out_of_int64_file_size():
    from pydantic import ValidationError
    from platform_core.external_algorithm_platform import ChangLianWeightMutationPayload
    with pytest.raises(ValidationError):
        ChangLianWeightMutationPayload(algoVersionId=501, fileSize=9223372036854775808)


def test_compute_platform_catalog_rejects_cycles_orphans_and_duplicate_ids():
    from platform_core.compute_platform_catalog import compute_platform_catalog
    valid = [
        {"computePlatformId": 100, "parentId": 0, "delFlag": 0},
        {"computePlatformId": 101, "parentId": 100, "delFlag": 0},
    ]
    assert set(compute_platform_catalog(valid)) == {"100", "101"}
    with pytest.raises(ValueError):
        compute_platform_catalog([valid[0], valid[0]])
    with pytest.raises(ValueError):
        compute_platform_catalog([{"computePlatformId": 101, "parentId": 999}])
    with pytest.raises(ValueError):
        compute_platform_catalog([{"computePlatformId": 101, "parentId": 102}, {"computePlatformId": 102, "parentId": 101}])


def test_compute_platform_list_all_explicitly_requests_children():
    class ComputePlatformSession:
        def __init__(self):
            self.calls = []

        def request(self, method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            return FakeResponse({"code": 200, "data": []})

    session = ComputePlatformSession()
    client = _authenticated_mutation_client(session)
    client.compute_platforms()
    _, path, kwargs = session.calls[-1]
    assert path.endswith("/internal/base/compute-platform/listAll")
    assert kwargs["params"]["showChildren"] == "true"


@pytest.mark.parametrize("with_tags,expected", [(None, None), (True, {"withTags": "true"}), (False, {"withTags": "false"})])
def test_weight_info_optional_tags_query_preserves_default_contract(with_tags,expected):
    session=MutationSession()
    session.request=lambda method,url,**kwargs: (session.calls.append((method,url,kwargs)) or FakeResponse({"code":200,"data":{"weightId":2112456166616469504,"tags":["Car"]}}))
    client=_authenticated_mutation_client(session)
    result=client.weight_info("2112456166616469504",**({} if with_tags is None else {"with_tags":with_tags}))
    method,url,kwargs=session.calls[0]
    assert method=="GET" and url.endswith("/getInfo/2112456166616469504")
    assert kwargs.get("params")==expected
    assert kwargs["headers"]["Authorization"]=="Bearer token-1"
    assert result["data"]["tags"]==["Car"]


@pytest.mark.parametrize("weight_id", ["invalid", "1/other", "0", "-1", "9223372036854775808"])
def test_weight_info_rejects_invalid_int64_before_request(weight_id,tmp_path,monkeypatch):
    from platform_core.external_algorithm_platform import external_algorithm_platform_router
    def unexpected_client(self):pytest.fail("invalid browser ID must fail before creating a remote client")
    monkeypatch.setattr(ExternalAlgorithmPlatformService,"_client",unexpected_client)
    router=external_algorithm_platform_router(data_dir=tmp_path,get_project=lambda p:None,algorithms_file=lambda p:tmp_path/'a.json',secret_store_factory=MemorySecretStore)
    endpoint=next(r.endpoint for r in router.routes if r.path.endswith('/provider/weights/{weight_id}') and 'GET' in r.methods)
    with pytest.raises(PlatformError,match="weightId") as error:
        endpoint(weight_id,withTags=None)
    assert error.value.code=="EXTERNAL_WEIGHT_ID_INVALID" and error.value.status_code==400


@pytest.mark.parametrize("with_tags", [None, True, False])
def test_provider_weight_detail_router_projects_int64_and_redacts_without_mutating_client(tmp_path,monkeypatch,with_tags):
    from platform_core.external_algorithm_platform import external_algorithm_platform_router
    calls=[]
    original={"code":200,"data":{"weightId":2112456166616469504,"productId":2102998777790074880,"tags":["Car"],"remark":None,"extension":{"token":"private","newField":[]}}}
    class Client:
        def weight_info(self,weight_id,**kwargs):
            calls.append((weight_id,kwargs));return original
    monkeypatch.setattr(ExternalAlgorithmPlatformService,"_client",lambda self:Client())
    router=external_algorithm_platform_router(data_dir=tmp_path,get_project=lambda p:None,algorithms_file=lambda p:tmp_path/"a.json",secret_store_factory=MemorySecretStore)
    endpoint=next(r.endpoint for r in router.routes if r.path.endswith('/provider/weights/{weight_id}') and 'GET' in r.methods)
    result=endpoint('2112456166616469504',withTags=with_tags)
    assert result["response"]["data"]["weightId"]=="2112456166616469504"
    assert result["response"]["data"]["productId"]=="2102998777790074880"
    assert result["response"]["data"]["tags"]==["Car"] and result["response"]["data"]["remark"] is None
    assert result["response"]["data"]["extension"]=={"token":"***","newField":[]}
    assert original["data"]["extension"]["token"]=="private"
    assert isinstance(original["data"]["weightId"],int)
    assert calls==[('2112456166616469504',{} if with_tags is None else {"with_tags":with_tags})]


@pytest.mark.parametrize("body,status,error", [({"code":500,"msg":"unsupported withTags"},200,"unsupported"),({"code":200,"data":None},400,"HTTP 400")])
def test_weight_tags_query_errors_do_not_fallback_or_retry(body,status,error):
    session=MutationSession()
    session.request=lambda method,url,**kwargs:(session.calls.append((method,url,kwargs)) or FakeResponse(body,status))
    client=_authenticated_mutation_client(session)
    with pytest.raises(RuntimeError,match=error):
        client.weight_info('2112456166616469504',with_tags=True)
    assert len(session.calls)==1


def test_weight_page_tags_uses_official_filters_and_auth():
    session=MutationSession()
    session.request=lambda method,url,**kwargs:(session.calls.append((method,url,kwargs)) or FakeResponse({"code":200,"data":[],"total":0}))
    client=_authenticated_mutation_client(session)
    client.weight_page(page_num=1,page_size=50,algoVersionId='2109729657292197888',withTags='true')
    method,url,kwargs=session.calls[0]
    assert method=='GET' and url.endswith('/algorithm-weight/list')
    assert kwargs['params']=={'pageNum':1,'pageSize':50,'algoVersionId':'2109729657292197888','withTags':'true'}
    assert kwargs['headers']['Authorization']=='Bearer token-1'


def test_provider_browser_list_projections_preserve_int64_before_json(tmp_path,monkeypatch):
    from fastapi import Request
    from platform_core.external_algorithm_platform import external_algorithm_platform_router
    payload={"code":200,"data":[{"weightId":2112456166616469504,"algoVersionId":2109729657292197888,"productId":2102998777790074880}],"total":1}
    class Client:
        def products(self,**kwargs):return payload
        def version_list_by_product(self,value):return payload
        def weight_list_by_version(self,value):return payload
        def weight_page(self,**kwargs):return payload
    monkeypatch.setattr(ExternalAlgorithmPlatformService,"_client",lambda self:Client())
    router=external_algorithm_platform_router(data_dir=tmp_path,get_project=lambda p:None,algorithms_file=lambda p:tmp_path/'a.json',secret_store_factory=MemorySecretStore)
    routes={r.path.rsplit('/provider/',1)[-1]:r.endpoint for r in router.routes if 'GET' in r.methods}
    request=Request({'type':'http','query_string':b'withTags=true'})
    for result in [routes['products'](request),routes['versions/by-product/{product_id}']('1'),routes['weights/by-version/{algo_version_id}']('2'),routes['weights/page'](request,pageNum=1,pageSize=50)]:
        row=result['response']['data'][0]
        assert row['weightId']=='2112456166616469504' and row['algoVersionId']=='2109729657292197888' and row['productId']=='2102998777790074880'
    assert isinstance(payload['data'][0]['weightId'],int)


def test_weight_info_default_keeps_existing_publisher_client_call_compatible():
    session=MutationSession()
    session.request=lambda method,url,**kwargs:(session.calls.append((method,url,kwargs)) or FakeResponse({"code":200,"data":{"weightId":"legacy-weight-1","tags":["Car"]}}))
    client=_authenticated_mutation_client(session)
    assert client.weight_info('legacy-weight-1')['data']['tags']==['Car']
    assert session.calls[0][1].endswith('/getInfo/legacy-weight-1') and 'params' not in session.calls[0][2]


@pytest.mark.parametrize("response", [None, {}, {"data": None}, {"data": {"records": []}},
    {"data": [None]}, {"code": 500, "data": []}, {"data": [], "total": 7},
    {"data": [{"productId": "p1", "productName": "产品", "productType": 3, "status": 1}] * 2}])
def test_invalid_product_observation_preserves_last_valid_generation(tmp_path, response):
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    path = tmp_path / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    service.sync(project_id="p", algorithms_path=path)
    original_cache = service.repository.cache()
    original_rows = list_algorithms(path)
    class BrokenClient(FakeChangLianClient):
        def products(self, **filters): return response
    service.client_factory = BrokenClient
    with pytest.raises(PlatformError):
        service.sync(project_id="p", algorithms_path=path)
    assert service.repository.cache() == original_cache
    assert list_algorithms(path) == original_rows


def test_suspected_deletion_does_not_cancel_running_training(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskRecord, TaskKind, TaskRepository
    service = _configured_external_service(tmp_path, FakeChangLianClient)
    path = tmp_path / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    service.sync(project_id="p", algorithms_path=path)
    row = list_algorithms(path)[0]
    artifacts = ArtifactStore(tmp_path / "task_runtime/artifacts")
    tasks = TaskRepository(tmp_path / "task_runtime/tasks.sqlite3")
    artifacts.atomic_write_json("active-training", "request.json", {"algorithm_asset_id": row["id"]})
    tasks.create(TaskRecord.new("active-training", "p", TaskKind.TRAINING, "request.json", "training:remote:p"))
    tasks.claim_next("trainer", (TaskKind.TRAINING,), (), 30)
    class EmptyClient(FakeChangLianClient):
        def products(self, **filters): return {"code": 200, "data": [], "total": 0}
    service.client_factory = EmptyClient
    service.sync(project_id="p", algorithms_path=path)
    assert tasks.get("active-training").status.value == "RUNNING"
    assert list_algorithms(path)[0]["external_deletion_status"] == "SUSPECTED_DELETED"
    service.client_factory = FakeChangLianClient
    service.sync(project_id="p", algorithms_path=path)
    assert list_algorithms(path)[0]["external_deletion_status"] == "NORMAL"
    assert tasks.get("active-training").status.value == "RUNNING"


@pytest.mark.parametrize("status,body", [(403, {"code": 403}), (500, {"code": 200, "data": []}),
    (200, {"code": 500, "data": []})])
def test_real_product_http_errors_never_become_empty_success(status, body):
    session = FakeSession()
    session.request = lambda *a, **k: FakeResponse(body, status)
    client = _authenticated_mutation_client(session)
    with pytest.raises(Exception):
        client.products(status="")


def test_history_sync_preserves_surviving_versions_when_retired_version_is_still_listed(tmp_path: Path):
    import sqlite3

    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.version_retirement_store import upsert_tombstone

    path = tmp_path / "history" / "algorithms.json"
    products = [{"productId": "p1", "productName": "History product"}]
    mirror_products_to_algorithms(
        algorithms_path=path, products=products, categories=[], analyses_by_product={},
        synced_at="2026-01-01T00:00:00+00:00",
    )

    class HistoryClient:
        def version_list_by_product(self, product_id):
            return [{"algoVersionId": f"v{n}", "versionName": f"Version {n}", "versionNo": f"{n}.0.0"}
                    for n in range(5, 0, -1)]

        def weight_list_by_version(self, version_id):
            return [{"weightId": f"w-{version_id}", "algoVersionId": version_id}]

    client = HistoryClient()
    assert sync_external_history(algorithms_path=path, client=client, products=products)["versions_imported"] == 5
    repository = open_algorithm_repository(path)
    algorithm = repository.read_all()[0]
    algorithm_id = algorithm["id"]
    versions = {row["external_version_id"]: row["id"] for row in algorithm["versions"]}
    repository.patch_algorithm(algorithm_id, {"current_version_id": versions["v5"]})
    repository.rollback_version(
        algorithm_id, versions["v4"], expected_current_version_id=versions["v5"], operation={},
        now="2026-12-02T00:00:00+00:00", delete_current_version=True,
    )
    with sqlite3.connect(repository.db_path) as connection:
        upsert_tombstone(
            connection, project_id=repository.project_id, algorithm_id=algorithm_id,
            version_id=versions["v5"], external_algo_version_id="v5", state="RETIRED",
            operation_id="test-retirement", now="2026-12-02T00:00:00+00:00",
        )

    synced = sync_external_history(algorithms_path=path, client=client, products=products)
    assert synced["versions_imported"] == 4
    surviving = repository.read_one(algorithm_id)
    assert surviving["current_version_id"] == versions["v4"]
    assert {row["external_version_id"] for row in surviving["versions"]} == {"v1", "v2", "v3", "v4"}
    archived = repository.attach_version_if_current(
        algorithm_id,
        {"id": "local-v6", "version_name": "Next local version", "version_no": "6.0.0"},
        expected_current_version_id=versions["v4"],
    )
    assert archived["id"] == "local-v6"
    assert repository.read_one(algorithm_id)["current_version_id"] == "local-v6"


def test_history_sync_imports_versions_and_weights_idempotently(tmp_path: Path):
    from platform_core.external_algorithm_platform import (
        _stable_external_id, mirror_products_to_algorithms, sync_external_history,
    )
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    path = tmp_path / "history" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "history product"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1", "analysisName": "detect"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )

    class HistoryClient:
        def version_list_by_product(self, product_id):
            assert product_id == "p1"
            return [{"algoVersionId": "v1", "versionName": "first", "versionNo": "1.0.0"}]
        def weight_list_by_version(self, version_id):
            assert version_id == "v1"
            return [{"weightId": "w1", "algoVersionId": "v1", "fileName": "model.pt",
                     "filePath": "oss://bucket/model.pt", "fileSize": 10,
                     "fileSha256": "a" * 64, "chipCode": "rk3588"}]

    first = sync_external_history(
        algorithms_path=path, client=HistoryClient(),
        products=[{"productId": "p1"}], synced_at="2026-01-01T00:00:00+00:00",
    )
    assert first["versions"] == 1 and first["weights"] == 1 and first["history_errors"] == 0
    repository = open_algorithm_repository(path)
    algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
    algorithm_id = algorithm["id"]
    versions = algorithm["versions"]
    assert len(versions) == 1
    assert versions[0]["external_version_id"] == "v1"
    assert versions[0]["external_weights"][0]["weight_id"] == "w1"
    assert versions[0]["training_eligible"] is False
    assert algorithm.get("current_version_id") in (None, "")

    repository.attach_version(algorithm_id, {"id": "local-current", "version_name": "local"})
    repository.patch_version(
        algorithm_id, versions[0]["id"],
        {"training_status": "SUCCEEDED", "artifact_verified": True,
         "external_weights": [{**versions[0]["external_weights"][0],
                               "download_status": "DOWNLOADED", "artifact_id": "artifact-1",
                               "artifact_verified": True}]},
        now="2026-01-01T00:00:00+00:00",
    )
    second = sync_external_history(
        algorithms_path=path, client=HistoryClient(),
        products=[{"productId": "p1"}], synced_at="2026-01-02T00:00:00+00:00",
    )
    assert second["versions"] == 1
    refreshed = open_algorithm_repository(path).read_one(algorithm_id)
    assert len(refreshed["versions"]) == 2
    assert refreshed["current_version_id"] == "local-current"
    imported = next(row for row in refreshed["versions"] if row.get("external_version_id") == "v1")
    assert imported["training_status"] == "SUCCEEDED"
    assert imported["artifact_verified"] is True
    assert imported["external_weights"][0]["download_status"] == "DOWNLOADED"
    assert imported["external_weights"][0]["artifact_id"] == "artifact-1"


def test_history_weight_failure_preserves_previous_weights(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    path = tmp_path / "history-failure" / "algorithms.json"
    path.parent.mkdir(parents=True); save_algorithms(path, [])
    mirror_products_to_algorithms(algorithms_path=path, products=[{"productId": "p1", "productName": "p"}], categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]}, synced_at="2026-01-01T00:00:00+00:00")

    class Client:
        fail = False
        def version_list_by_product(self, product_id):
            return [{"algoVersionId": "v1", "versionNo": "1"}]
        def weight_list_by_version(self, version_id):
            if self.fail:
                raise RuntimeError("upstream 503")
            return [{"weightId": "w1", "algoVersionId": "v1", "fileName": "m.pt"}]

    client = Client()
    sync_external_history(algorithms_path=path, client=client, products=[{"productId": "p1"}], synced_at="2026-01-01T00:00:00+00:00")
    client.fail = True
    second = sync_external_history(algorithms_path=path, client=client, products=[{"productId": "p1"}], synced_at="2026-01-02T00:00:00+00:00")
    assert second["history_errors"] == 1 and second["weights_unknown"] == 1
    repository = open_algorithm_repository(path)
    algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
    imported = next(row for row in algorithm["versions"] if row.get("external_version_id") == "v1")
    assert imported["external_weights"][0]["weight_id"] == "w1"
    assert imported["external_weights_status"] == "UNKNOWN"


def test_history_sync_reports_truncation(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms

    path = tmp_path / "history-truncated" / "algorithms.json"
    path.parent.mkdir(parents=True); save_algorithms(path, [])
    mirror_products_to_algorithms(algorithms_path=path, products=[{"productId": "p1", "productName": "p"}], categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]}, synced_at="2026-01-01T00:00:00+00:00")

    class Client:
        def version_list_by_product(self, product_id):
            return [{"algoVersionId": "v1"}, {"algoVersionId": "v2"}]
        def weight_list_by_version(self, version_id):
            return []

    result = sync_external_history(algorithms_path=path, client=Client(), products=[{"productId": "p1"}], max_versions=1)
    assert result["truncated"] == 1
    assert result["versions"] == 1


def test_history_sync_resumes_from_the_persisted_cursor(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    data = tmp_path / "resume"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "a"}, {"productId": "p2", "productName": "b"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1"}], "p2": [{"analysisId": "a2"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )
    version_calls: list[str] = []
    weight_calls: list[str] = []

    class Client:
        def version_list_by_product(self, product_id):
            version_calls.append(product_id)
            return {
                "p1": [{"algoVersionId": "v1"}, {"algoVersionId": "v2"}],
                "p2": [{"algoVersionId": "v3"}, {"algoVersionId": "v4"}],
            }[product_id]

        def weight_list_by_version(self, version_id):
            weight_calls.append(version_id)
            return [{"weightId": f"w-{version_id}", "algoVersionId": version_id, "fileName": "m.pt"}]

    products = [{"productId": "p1"}, {"productId": "p2"}]
    first = sync_external_history(
        algorithms_path=path, client=Client(), products=products, data_dir=data,
        project_id="p", max_versions=2,
    )
    assert first["truncated"] == 1 and first["pass_completed"] == 0
    assert first["versions"] == 2
    assert weight_calls == ["v1", "v2"]
    cursor = data / "external_history_sync" / "CHANG_LIAN-p.json"
    assert cursor.is_file()

    weight_calls.clear()
    second = sync_external_history(
        algorithms_path=path, client=Client(), products=products, data_dir=data,
        project_id="p", max_versions=2,
    )
    assert second["truncated"] == 0 and second["pass_completed"] == 1
    assert second["versions"] == 2
    assert weight_calls == ["v3", "v4"]
    assert not cursor.exists()

    repository = open_algorithm_repository(path)
    imported = {
        str(version.get("external_version_id"))
        for row in repository.read_all() for version in row.get("versions", [])
        if version.get("external_version_id")
    }
    assert imported == {"v1", "v2", "v3", "v4"}


def test_history_sync_keeps_every_weight_of_a_partially_reached_version(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    data = tmp_path / "weights"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "a"}],
        categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )

    class Client:
        def version_list_by_product(self, product_id):
            return [{"algoVersionId": "v1"}]

        def weight_list_by_version(self, version_id):
            return [
                {"weightId": f"w{index}", "algoVersionId": version_id, "fileName": "m.pt"}
                for index in range(3)
            ]

    result = sync_external_history(
        algorithms_path=path, client=Client(), products=[{"productId": "p1"}],
        data_dir=data, project_id="p", max_weights=1,
    )
    assert result["truncated"] == 1
    algorithm = next(row for row in open_algorithm_repository(path).read_all()
                     if row.get("external_product_id") == "p1")
    version = next(row for row in algorithm["versions"] if row.get("external_version_id") == "v1")
    assert version["external_weights_status"] == "OBSERVED"
    assert {row["weight_id"] for row in version["external_weights"]} == {"w0", "w1", "w2"}


def test_history_sync_ignores_a_cursor_from_another_connection(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms

    data = tmp_path / "tenant"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "a"}, {"productId": "p2", "productName": "b"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1"}], "p2": [{"analysisId": "a2"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )

    class TenantClient:
        base_url = "https://tenant-a.example"
        access_key = "key-a"
        calls = []

        def version_list_by_product(self, product_id):
            self.calls.append(product_id)
            return {"p1": [{"algoVersionId": "v1"}, {"algoVersionId": "v2"}],
                    "p2": [{"algoVersionId": "v3"}, {"algoVersionId": "v4"}]}[product_id]

        def weight_list_by_version(self, version_id):
            return []

    products = [{"productId": "p1"}, {"productId": "p2"}]
    first = sync_external_history(
        algorithms_path=path, client=TenantClient(), products=products,
        data_dir=data, project_id="p", max_versions=2,
    )
    assert first["truncated"] == 1

    class OtherTenant(TenantClient):
        base_url = "https://tenant-b.example"
        access_key = "key-b"

    other = OtherTenant()
    second = sync_external_history(
        algorithms_path=path, client=other, products=products,
        data_dir=data, project_id="p", max_versions=10,
    )
    # A different connection/tenant must start a fresh pass, never resume the
    # other tenant's position.
    assert other.calls[0] == "p1"
    assert second["versions"] == 4 and second["pass_completed"] == 1


def test_mirror_refuses_to_overwrite_an_algorithm_from_another_connection(tmp_path: Path):
    from platform_core.external_algorithm_platform import mirror_products_to_algorithms
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    path = tmp_path / "tenant-mirror" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    common = dict(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "a"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )
    mirror_products_to_algorithms(**common, connection_fingerprint="fp-a")
    with pytest.raises(ValueError, match="EXTERNAL_CONNECTION_IDENTITY_CONFLICT"):
        mirror_products_to_algorithms(**common, connection_fingerprint="fp-b")
    row = next(
        item for item in open_algorithm_repository(path).read_all()
        if item.get("external_product_id") == "p1"
    )
    assert row["external_connection_fingerprint"] == "fp-a"


def test_history_sync_skips_products_owned_by_another_connection(tmp_path: Path):
    from platform_core.external_algorithm_platform import (
        mirror_products_to_algorithms, sync_external_history,
    )
    from platform_core.algorithms import save_algorithms

    data = tmp_path / "tenant-history"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "a"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1"}]},
        synced_at="2026-01-01T00:00:00+00:00",
        connection_fingerprint="fp-a",
    )

    class OtherTenant:
        base_url = "https://tenant-b.example"
        access_key = "key-b"

        def version_list_by_product(self, product_id):
            raise AssertionError("another tenant's product must not be read")

        def weight_list_by_version(self, version_id):
            raise AssertionError("another tenant's weight must not be read")

    result = sync_external_history(
        algorithms_path=path, client=OtherTenant(),
        products=[{"productId": "p1"}], data_dir=data, project_id="p",
    )
    assert result["connection_conflicts"] == 1
    assert result["versions"] == 0 and result["weights"] == 0


def test_history_sync_reuses_a_published_local_version(tmp_path: Path):
    import sqlite3
    from platform_core.external_algorithm_platform import PROVIDER_CHANGLIAN, mirror_products_to_algorithms, sync_external_history
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    data = tmp_path / "data"; path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True); save_algorithms(path, [])
    mirror_products_to_algorithms(algorithms_path=path, products=[{"productId": "p1", "productName": "p"}], categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]}, synced_at="2026-01-01T00:00:00+00:00")
    repository = open_algorithm_repository(path)
    algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
    algorithm_id = algorithm["id"]
    repository.attach_version(algorithm_id, {"id": "published-local", "version_name": "local published"})
    publications = data / "external_algorithm_publish" / "publications.sqlite3"
    publications.parent.mkdir(parents=True)
    database = sqlite3.connect(publications)
    database.execute("CREATE TABLE external_version_publications (provider TEXT, project_id TEXT, algorithm_id TEXT, version_id TEXT, external_algo_version_id TEXT)")
    database.execute("INSERT INTO external_version_publications VALUES (?,?,?,?,?)", (PROVIDER_CHANGLIAN, "p", algorithm_id, "published-local", "v1"))
    database.commit(); database.close()

    class Client:
        def version_list_by_product(self, product_id):
            return [{"algoVersionId": "v1", "versionNo": "1"}]
        def weight_list_by_version(self, version_id):
            return []

    result = sync_external_history(algorithms_path=path, client=Client(), products=[{"productId": "p1"}], data_dir=data, project_id="p")
    assert result["versions"] == 1
    refreshed = open_algorithm_repository(path).read_one(algorithm_id)
    assert len(refreshed["versions"]) == 1
    assert refreshed["versions"][0]["id"] == "published-local"
    assert refreshed["versions"][0]["external_version_id"] == "v1"
    assert refreshed["versions"][0]["version_name"] == "local published"
    assert refreshed["versions"][0].get("source_type") != "EXTERNAL_IMPORT"
    assert refreshed["current_version_id"] == "published-local"


def test_service_downloads_weight_and_updates_external_status(tmp_path: Path, monkeypatch):
    import hashlib
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from platform_core.external_algorithm_platform import (
        ExternalAlgorithmPlatformService, mirror_products_to_algorithms,
    )
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository, open_retirement_mutation_store
    from tests.unit.test_external_algorithm_platform import MemorySecretStore

    payload = b"service-model-bytes" * 100
    active_during_transfer = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            rows = retirement.reservation_list(**scope, algorithm_id=algorithm["id"], unresolved_only=True)
            active_during_transfer.append([row["kind"] for row in rows if row["state"] == "ACTIVE"])
            self.send_response(200); self.send_header("Content-Length", str(len(payload))); self.end_headers(); self.wfile.write(payload)
        def log_message(self, *_): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        data = tmp_path / "data"; path = data / "projects" / "p" / "algorithms.json"
        path.parent.mkdir(parents=True); save_algorithms(path, [])
        mirror_products_to_algorithms(algorithms_path=path, products=[{"productId": "p1", "productName": "p"}], categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]}, synced_at="2026-01-01T00:00:00+00:00")
        repository = open_algorithm_repository(path)
        algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
        repository.attach_version(algorithm["id"], {
            "id": "v1", "version_name": "v1", "external_weights": [{
                "weight_id": "w1", "file_name": "model.pt", "file_path": f"http://127.0.0.1:{server.server_port}/model.pt",
                "file_size": len(payload), "file_sha256": hashlib.sha256(payload).hexdigest(),
                "download_status": "REMOTE_ONLY",
            }],
        }, make_current=False)
        retirement, scope = open_retirement_mutation_store(path)
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        class FakeArtifactRepository:
            def __init__(self):
                self.rows = {}

            def get(self, artifact_id):
                return self.rows.get(artifact_id)

            def config(self):
                return {"storage_source_id": "oss-main"}

        class FakeArtifacts:
            def __init__(self):
                self.repository = FakeArtifactRepository()

            def ensure_uploaded(self, discovered):
                row = {
                    "artifact_id": "ext-test",
                    "project_id": discovered["project_id"],
                    "algorithm_id": discovered["algorithm_id"],
                    "version_id": discovered["version_id"],
                    "storage_status": "UPLOADED",
                    "storage_error": "",
                    "sha256": str(discovered.get("sha256") or ""),
                    "size_bytes": int(discovered.get("size_bytes") or 0),
                    "target": str(discovered.get("target") or ""),
                    "chip_code": str(discovered.get("chip_code") or ""),
                    "storage_source_id": "oss-main",
                    "object_key": f"artifacts/ext-test/{discovered.get('sha256') or ''}",
                }
                self.repository.rows[row["artifact_id"]] = row
                return row
        fake_artifacts = FakeArtifacts()
        service._model_service = lambda: fake_artifacts
        import platform_core.external_algorithm_platform as platform_module
        monkeypatch.setattr(
            ExternalAlgorithmPlatformService, "_pt_security_evidence",
            staticmethod(lambda _path, **_kwargs: {
                "status": "VERIFIED", "source": "sandbox", "detail": "",
                "trainable": True,
                "labels": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}],
                "class_count": 2, "task": "detect", "framework": "ultralytics",
            }),
        )
        result = service.download_weight(project_id="p", algorithm_id=algorithm["id"], version_id="v1", weight_id="w1", allow_private=True)
        assert active_during_transfer == [["external_weight_download"]]
        assert not retirement.reservation_list(**scope, algorithm_id=algorithm["id"], unresolved_only=True)
        assert result["weight"]["download_status"] == "DOWNLOADED"
        assert result["weight"]["remote_sha256_verified"] is True
        assert (data / result["weight"]["local_path"]).is_file()
        assert result["weight"]["artifact_id"] == "ext-test"
        refreshed = open_algorithm_repository(path).read_one(algorithm["id"])
        imported = next(row for row in refreshed["versions"] if row["id"] == "v1")
        assert imported["pretrained_eligible"] is True
        assert imported["pretrained_sha256"] == hashlib.sha256(payload).hexdigest()
        assert imported["label_schema"] == [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}]
        assert imported["class_count"] == 2
        bases = service.pretrained_bases(project_id="p", algorithm_id=algorithm["id"])
        assert bases[0]["version_id"] == "v1"
        assert bases[0]["labels"][1] == {"class_id": 1, "code": "smoke"}
        assert result["weight"]["storage_status"] == "UPLOADED"
        listed = service.external_weights(project_id="p", algorithm_id=algorithm["id"], version_id="v1")
        assert listed[0]["download_status"] == "DOWNLOADED"
        assert listed[0]["artifact_id"] == result["weight"]["artifact_id"]
        repository.patch_version(algorithm["id"], "v1", {"external_weights": [listed[0], {
            "weight_id": "w2", "file_name": "second.pt",
            "file_path": f"http://127.0.0.1:{server.server_port}/second.pt",
            "file_size": len(payload), "file_sha256": hashlib.sha256(payload).hexdigest(),
            "download_status": "REMOTE_ONLY",
        }]}, now="2026-01-02T00:00:00+00:00")
        batch = service.download_pending_weights(project_id="p", limit=1, allow_private=True)
        assert batch["downloaded"] == 1 and batch["skipped"] == 1
        assert (data / batch["checkpoint"]).is_file()
    finally:
        server.shutdown()


def test_batch_download_cancels_between_weights_and_keeps_checkpoint(tmp_path: Path):
    from platform_core.model_artifacts import ModelArtifactConfigPayload

    payloads = {"/a.onnx": b"one", "/b.onnx": b"two"}
    server, base, traffic = _weight_bytes_server(payloads)
    try:
        data, _, _, _ = _external_algorithm_project(tmp_path, [
            _foreign_weight(str(i), path[1:], sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + path)
            for i, (path, payload) in enumerate(payloads.items(), start=1)
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=MemorySecretStore)
        service._model_service().save_config(
            ModelArtifactConfigPayload(storage_source_id="default_local", auto_upload_enabled=True),
        )
        events = []

        def progress(state):
            events.append(state["stage"])

        with pytest.raises(InterruptedError):
            service.download_pending_weights(
                project_id="p", limit=5, allow_private=True, on_progress=progress,
                should_cancel=lambda: "weight_checkpointed" in events,
            )
        checkpoint = json.loads((data / "external_weight_downloads" / "p.json").read_text(encoding="utf-8"))
        assert traffic["paths"] == ["/a.onnx"]
        assert events == ["downloading", "weight_checkpointed"]
        assert checkpoint["summary"]["attempted"] == checkpoint["summary"]["downloaded"] == 1
        assert list(checkpoint["completed"].values()) == ["DOWNLOADED:" + hashlib.sha256(payloads["/a.onnx"]).hexdigest()]
        resumed = service.download_pending_weights(project_id="p", limit=5, allow_private=True)
        assert traffic["paths"] == ["/a.onnx", "/b.onnx"]
        assert resumed["attempted"] == resumed["downloaded"] == 1
    finally:
        server.shutdown()
        server.server_close()


def test_weight_url_resolution_rejects_untrusted_and_unknown_object_sources(tmp_path: Path):
    import pytest
    from platform_core.errors import PlatformError
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=lambda: MemorySecretStore())
    url, trusted = service._resolve_weight_url("https://files.example/model.pt")
    assert url == "https://files.example/model.pt" and trusted is False
    with pytest.raises(PlatformError) as unsupported:
        service._resolve_weight_url("ftp://files.example/model.pt")
    assert unsupported.value.code == "EXTERNAL_WEIGHT_FILE_URI_UNSUPPORTED"
    with pytest.raises(PlatformError) as missing:
        service._resolve_weight_url("oss://unconfigured/model.pt")
    assert missing.value.code == "EXTERNAL_WEIGHT_STORAGE_NOT_CONFIGURED"
    from platform_core.storage import StorageSourceRepository
    sources = StorageSourceRepository(tmp_path / "storage" / "storage_sources.sqlite3")
    source = sources.create({
        "id": "oss-main", "name": "OSS", "type": "oss",
        "config": {"bucket": "bucket", "endpoint": "https://oss.example"},
        "secret_ref": "storage:oss-main",
    })
    from platform_core.secrets import SecretCredentialStore
    memory = MemorySecretStore()
    SecretCredentialStore(memory).set(source.secret_ref, {"access_key_id": "ak", "access_key_secret": "sk"})
    service = ExternalAlgorithmPlatformService(data_dir=tmp_path, secret_store_factory=lambda: memory)
    url, trusted = service._resolve_weight_url("oss://bucket/model.pt")
    assert trusted is True
    assert url.startswith("https://")


def test_version_states_separate_current_latest_trainable_and_pretrained(tmp_path: Path):
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService, mirror_products_to_algorithms
    from platform_core.algorithms import save_algorithms
    from platform_core.algorithm_repository import open_algorithm_repository

    data = tmp_path / "data"; path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True); save_algorithms(path, [])
    mirror_products_to_algorithms(algorithms_path=path, products=[{"productId": "p1", "productName": "p"}], categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]}, synced_at="2026-01-01T00:00:00+00:00")
    repository = open_algorithm_repository(path)
    algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
    repository.attach_version(algorithm["id"], {"id": "trained", "version_no": "1.0.0", "training_status": "SUCCEEDED", "artifact_verified": True, "framework": "ultralytics"})
    repository.attach_version(algorithm["id"], {"id": "imported", "version_no": "9.0.0", "pretrained_eligible": True, "training_status": "IMPORTED", "artifact_verified": False}, make_current=False)
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    states = service.version_states(project_id="p", algorithm_id=algorithm["id"])
    assert states["current"]["version_id"] == "trained"
    assert states["latest"]["version_id"] == "imported"
    assert states["latest_trainable"]["version_id"] == "trained"
    assert states["latest_pretrained"]["version_id"] == "imported"

# ---------------------------------------------------------------------------
# P0-A: external weight identity, classification, storage separation, recovery
# ---------------------------------------------------------------------------
import hashlib


class _FakeArtifactRepository:
    def __init__(self, *, storage_configured: bool = True):
        self.rows: dict[str, dict] = {}
        self.list_rows: list[dict] = []
        self.storage_configured = storage_configured

    def get(self, artifact_id):
        return self.rows.get(artifact_id)

    def list(self, **_kwargs):
        return list(self.list_rows)

    def config(self):
        return {"storage_source_id": "oss-main" if self.storage_configured else ""}


class _FakeModelService:
    def __init__(self, *, upload_ok: bool = True, storage_configured: bool = True,
                 repository=None):
        self.repository = repository or _FakeArtifactRepository(
            storage_configured=storage_configured,
        )
        self.upload_ok = upload_ok
        self.ensure_calls: list[dict] = []
        self.retry_calls: list[str] = []

    def ensure_uploaded(self, discovered):
        self.ensure_calls.append(dict(discovered))
        if not self.repository.storage_configured:
            status, error = "PENDING", "尚未配置算法与转换结果存储源"
        elif self.upload_ok:
            status, error = "UPLOADED", ""
        else:
            status, error = "FAILED", "oss unavailable"
        row = {
            "artifact_id": discovered["artifact_id"],
            "project_id": discovered["project_id"],
            "algorithm_id": discovered["algorithm_id"],
            "version_id": discovered["version_id"],
            "storage_status": status,
            "storage_error": error,
            "sha256": str(discovered.get("sha256") or ""),
            "size_bytes": int(discovered.get("size_bytes") or 0),
            "target": str(discovered.get("target") or ""),
            "chip_code": str(discovered.get("chip_code") or ""),
            "storage_source_id": "oss-main",
            "object_key": f"artifacts/{discovered['artifact_id']}/{discovered.get('sha256') or ''}",
        }
        self.repository.rows[row["artifact_id"]] = row
        return row

    def retry(self, artifact_id):
        self.retry_calls.append(str(artifact_id))
        row = {**self.repository.rows[str(artifact_id)], "storage_status": "UPLOADED", "storage_error": ""}
        self.repository.rows[str(artifact_id)] = row
        return row


def _weight_bytes_server(payloads):
    """Serve one payload per path; returns (server, base url, request counter)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    state = {"requests": 0, "paths": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"] += 1
            state["paths"].append(self.path)
            payload = payloads.get(self.path)
            if payload is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}", state


def _external_algorithm_project(tmp_path, weights, *, version_extra=None):
    from platform_core.algorithm_repository import open_algorithm_repository
    data = tmp_path / "data"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path,
        products=[{"productId": "p1", "productName": "p"}],
        categories=[],
        analyses_by_product={"p1": [{"analysisId": "a1"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )
    repository = open_algorithm_repository(path)
    algorithm = next(row for row in repository.read_all() if row.get("external_product_id") == "p1")
    repository.attach_version(algorithm["id"], {
        "id": "v1",
        "version_name": "v1",
        "source_type": "EXTERNAL_IMPORT",
        "external_version_id": "9001",
        "external_weights_status": "OBSERVED",
        "external_weights": weights,
        **(version_extra or {}),
    }, make_current=False)
    return data, path, repository, algorithm["id"]


def _foreign_weight(weight_id, file_name, *, sha, size, url, **extra):
    return {
        "weight_id": str(weight_id), "file_name": file_name,
        "file_sha256": sha, "file_size": size, "file_path": url,
        "download_status": "REMOTE_ONLY", "artifact_verified": False,
        **extra,
    }


def test_weight_role_classification_uses_canonical_targets_only():
    from platform_core.external_algorithm_platform import classify_external_weight
    pt = classify_external_weight({"file_name": "best.pt"})
    assert (pt["role"], pt["artifact_kind"], pt["target"], pt["registrable"]) == (
        "pt", "original", "original", True,
    )
    onnx = classify_external_weight({"file_name": "a.onnx"})
    assert (onnx["artifact_kind"], onnx["target"]) == ("conversion", "onnx")
    bmodel = classify_external_weight({"file_name": "b.bmodel", "chip_code": "bm1684x"})
    assert (bmodel["artifact_kind"], bmodel["target"]) == ("conversion", "sophon")
    om = classify_external_weight({"file_name": "c.om", "chip_code": "atlas300"})
    assert om["target"] == "ascend"
    engine = classify_external_weight({"file_name": "d.engine"})
    assert engine["auto_download"] is True and engine["registrable"] is False
    assert engine["reason"] == "TARGET_NOT_IN_CANONICAL_CATALOG"
    archive = classify_external_weight({"file_name": "e.zip"})
    assert archive["auto_download"] is False and archive["registrable"] is False
    assert archive["reason"] == "ROLE_NOT_PROVEN"


def test_rknn_without_a_chip_is_never_guessed(tmp_path):
    from platform_core.external_algorithm_platform import classify_external_weight
    classification = classify_external_weight({"file_name": "m.rknn", "chip_code": ""})
    assert classification["target"] == "rockchip"
    assert classification["registrable"] is False
    assert classification["reason"] == "CHIP_UNKNOWN"
    data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
        _foreign_weight("w-rknn", "m.rknn", sha="", size=10, url="http://127.0.0.1:1/m.rknn"),
        _foreign_weight("w-zip", "bundle.zip", sha="", size=10, url="http://127.0.0.1:1/b.zip"),
    ])
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    plan = service.weight_download_plan(project_id="p")
    by_id = {item["weight_id"]: item for item in plan["items"]}
    # RKNN is in the approved download scope but cannot be archived without a chip.
    assert by_id["w-rknn"]["state"] == "NEEDS_DOWNLOAD"
    assert by_id["w-rknn"]["registrable"] is False
    # An archive/unknown format keeps its metadata and is never fetched.
    assert by_id["w-zip"]["state"] == "UNCLASSIFIED"
    assert by_id["w-zip"]["reason"] == "ROLE_NOT_PROVEN"
    assert [item["weight_id"] for item in plan["needs"]] == ["w-rknn"]


def test_storage_failure_is_reported_and_retried_without_downloading_again(tmp_path):
    payload = b"converted-onnx" * 200
    digest = hashlib.sha256(payload).hexdigest()
    server, base, state = _weight_bytes_server({"/m.onnx": payload})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-onnx", "m.onnx", sha=digest, size=len(payload), url=base + "/m.onnx"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        broken = _FakeModelService(upload_ok=False)
        service._model_service = lambda: broken
        first = service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        assert first["downloaded"] == 1 and first["storage_failed"] == 1
        stored = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
        assert stored["download_status"] == "DOWNLOADED"
        assert stored["storage_status"] == "FAILED"
        assert stored["artifact_target"] == "onnx"
        assert stored["weight_role"] == "conversion"
        assert service.weight_download_plan(project_id="p")["counts"]["NEEDS_UPLOAD"] == 1
        # The local file is already verified: the retry must not transfer it again.
        healthy = _FakeModelService(upload_ok=True, repository=broken.repository)
        service._model_service = lambda: healthy
        second = service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        assert second["storage_uploaded"] == 1
        assert healthy.retry_calls and healthy.ensure_calls == []
        assert service.weight_download_plan(project_id="p")["counts"]["DONE"] == 1
    finally:
        server.shutdown()
    assert state["requests"] == 1


def test_archived_asset_is_not_downloaded_again(tmp_path):
    payload = b"already-owned" * 100
    digest = hashlib.sha256(payload).hexdigest()
    server, base, state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-done", "m.pt", sha=digest, size=len(payload), url=base + "/m.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        stable = _FakeModelService(upload_ok=True)
        service._model_service = lambda: stable
        service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        again = service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        assert again["attempted"] == 0 and again["remaining"] == 0
        assert service.weight_download_plan(project_id="p")["counts"]["DONE"] == 1
    finally:
        server.shutdown()
    assert state["requests"] == 1


def test_changed_remote_digest_downloads_new_bytes_and_keeps_the_old_asset(tmp_path):
    old_payload = b"old-pt" * 300
    new_payload = b"new-pt" * 300
    old_sha = hashlib.sha256(old_payload).hexdigest()
    new_sha = hashlib.sha256(new_payload).hexdigest()
    payloads = {"/old.pt": old_payload}
    server, base, state = _weight_bytes_server(payloads)
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-change", "m.pt", sha=old_sha, size=len(old_payload), url=base + "/old.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        model_service = _FakeModelService(upload_ok=True)
        service._model_service = lambda: model_service
        service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        first = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
        old_local = data / first["local_path"]
        old_artifact = first["artifact_id"]
        assert old_local.is_file()
        payloads["/new.pt"] = new_payload
        repository.patch_version(algorithm_id, "v1", {"external_weights": [{
            **first, "file_sha256": new_sha, "file_size": len(new_payload),
            "file_path": base + "/new.pt", "download_status": "REMOTE_CHANGED",
            "local_path": "", "local_sha256": "",
        }]}, now="2026-01-02T00:00:00+00:00")
        second = service.download_pending_weights(project_id="p", limit=10, allow_private=True)
        assert second["downloaded"] == 1
        refreshed = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
        assert refreshed["local_sha256"] == new_sha
        assert old_local.is_file() and old_local.read_bytes() == old_payload
        assert old_artifact in model_service.repository.rows
    finally:
        server.shutdown()
    assert state["requests"] == 2


def test_stale_checkpoint_does_not_block_a_changed_content(tmp_path):
    payload = b"current" * 100
    digest = hashlib.sha256(payload).hexdigest()
    data, _path, _repository, algorithm_id = _external_algorithm_project(tmp_path, [
        _foreign_weight("w-cp", "m.pt", sha=digest, size=len(payload), url="http://127.0.0.1:1/m.pt"),
    ])
    checkpoint = data / "external_weight_downloads" / "p.json"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    checkpoint.write_text(json.dumps({
        "schema_version": 1, "project_id": "p",
        "completed": {f"{algorithm_id}::v1::w-cp": "DOWNLOADED"},
    }), encoding="utf-8")
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    plan = service.weight_download_plan(project_id="p")
    assert plan["counts"]["NEEDS_DOWNLOAD"] == 1
    assert [item["weight_id"] for item in plan["needs"]] == ["w-cp"]


def test_pt_without_a_real_security_verification_is_never_training_ready(tmp_path):
    payload = b"fake-pt" * 300
    digest = hashlib.sha256(payload).hexdigest()
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-pt", "m.pt", sha=digest, size=len(payload), url=base + "/m.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        stable = _FakeModelService(upload_ok=True)
        service._model_service = lambda: stable
        result = service.download_weight(
            project_id="p", algorithm_id=algorithm_id, version_id="v1",
            weight_id="w-pt", allow_private=True,
        )
    finally:
        server.shutdown()
    version = repository.read_one(algorithm_id)["versions"][0]
    weight = result["weight"]
    # Download/archive facts are preserved, training qualification is not granted.
    assert weight["download_status"] == "DOWNLOADED"
    assert weight["storage_status"] == "UPLOADED"
    assert weight["pretrained_eligible"] is False
    assert weight["pretrained_ready"] is False
    assert weight["pretrained_security_status"] in {"INVALID", "SANDBOX_UNAVAILABLE", "UNKNOWN"}
    assert version["pretrained_ready"] is False
    assert "label_schema" not in version
    assert "pretrained_model_path" not in version


def test_second_pt_cannot_silently_replace_the_version_base(tmp_path, monkeypatch):
    import platform_core.external_algorithm_platform as platform_module
    first = b"first-pt" * 200
    second = b"second-pt" * 200
    server, base, _state = _weight_bytes_server({"/one.pt": first, "/two.pt": second})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w1", "one.pt", sha=hashlib.sha256(first).hexdigest(), size=len(first), url=base + "/one.pt"),
            _foreign_weight("w2", "two.pt", sha=hashlib.sha256(second).hexdigest(), size=len(second), url=base + "/two.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        stable = _FakeModelService(upload_ok=True)
        service._model_service = lambda: stable
        monkeypatch.setattr(
            ExternalAlgorithmPlatformService, "_pt_security_evidence",
            staticmethod(lambda _path, **_kwargs: {
                "status": "VERIFIED", "source": "sandbox", "detail": "",
                "trainable": True,
                "labels": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}],
                "class_count": 2, "task": "detect", "framework": "ultralytics",
            }),
        )
        service.download_weight(project_id="p", algorithm_id=algorithm_id, version_id="v1", weight_id="w1", allow_private=True)
        after_first = repository.read_one(algorithm_id)["versions"][0]
        service.download_weight(project_id="p", algorithm_id=algorithm_id, version_id="v1", weight_id="w2", allow_private=True)
        after_second = repository.read_one(algorithm_id)["versions"][0]
    finally:
        server.shutdown()
    for version in (after_first, after_second):
        assert version["pretrained_ready"] is False
        assert sorted(version["pretrained_source_conflict"]) == ["w1", "w2"]
        assert "pretrained_source_weight_id" not in version
        assert "pretrained_sha256" not in version


def test_enqueue_is_idempotent_for_one_project(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
    payload = b"needs-download" * 100
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-task", "m.pt", sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + "/m.pt"),
        ])
        repository = TaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts-host")
        service = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
            task_repository_factory=lambda: repository,
            task_artifacts_factory=lambda: artifacts,
        )
        first = service.enqueue_weight_download(project_id="p", trigger="sync")
        assert first["accepted"] is True
        second = service.enqueue_weight_download(project_id="p", trigger="sync")
        assert second["accepted"] is False and second["reason"] == "ALREADY_ACTIVE"
        tasks = repository.list(project_id="p", kinds=[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], limit=10)
        assert len(tasks.items) == 1
        assert service.read_download_demand("p")["state"] == "dispatched"
    finally:
        server.shutdown()


def test_compensation_dispatches_a_persisted_demand_and_respects_the_attempt_cap(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
    payload = b"compensation" * 100
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-c", "m.pt", sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + "/m.pt"),
        ])
        config = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
        )
        # A committed sync that could not create its task leaves only the demand.
        repository = TaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts-host")
        service = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
            task_repository_factory=lambda: repository,
            task_artifacts_factory=lambda: artifacts,
        )
        service.external_integration_enabled = lambda: True
        service.note_download_demand("p", source="sync:auto")
        dispatched = service.dispatch_weight_downloads(now=time.time())
        assert dispatched["dispatched"] == 1
        tasks = repository.list(project_id="p", kinds=[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], limit=10)
        assert len(tasks.items) == 1
        again = service.dispatch_weight_downloads(now=time.time() + 10_000)
        assert again["dispatched"] == 0 and again["deferred"] == 1
        service._write_download_demand("p", state="exhausted", attempts=99)
        assert service.dispatch_weight_downloads(now=time.time() + 20_000)["dispatched"] == 0
    finally:
        server.shutdown()


def test_patching_one_weight_keeps_the_other_weights_evidence(tmp_path):
    data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
        _foreign_weight("w1", "a.pt", sha="a" * 64, size=1, url=""),
        _foreign_weight("w2", "b.pt", sha="b" * 64, size=1, url=""),
    ])
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    service._patch_weight_record(
        project_id="p", algorithm_id=algorithm_id, version_id="v1", weight_id="w1",
        weight_fields={"download_status": "DOWNLOADED", "local_sha256": "a" * 64},
    )
    service._patch_weight_record(
        project_id="p", algorithm_id=algorithm_id, version_id="v1", weight_id="w2",
        weight_fields={"download_status": "DOWNLOADED", "local_sha256": "b" * 64},
    )
    weights = repository.read_one(algorithm_id)["versions"][0]["external_weights"]
    assert [row["download_status"] for row in weights] == ["DOWNLOADED", "DOWNLOADED"]
    assert [row["local_sha256"] for row in weights] == ["a" * 64, "b" * 64]


def test_unverified_external_pt_cannot_become_a_training_base(tmp_path):
    from platform_core.training_label_tasks import _iteration_base
    checkpoint = tmp_path / "hist.pt"
    checkpoint.write_bytes(b"not-a-real-checkpoint")
    algorithm = {"id": "a", "current_version_id": "", "versions": [{
        "id": "v1", "version_name": "imported", "pretrained_eligible": True,
        "pretrained_model_path": str(checkpoint), "training_status": "IMPORTED",
    }]}
    with pytest.raises(ValueError, match="安全验证"):
        _iteration_base(algorithm, "yolo11n.pt", "ultralytics", "v1")


def test_verified_external_pt_can_be_a_training_base(tmp_path):
    from platform_core.training_label_tasks import _iteration_base
    checkpoint = tmp_path / "hist.pt"
    checkpoint.write_bytes(b"verified-checkpoint")
    algorithm = {"id": "a", "current_version_id": "", "versions": [{
        "id": "v1", "version_name": "imported", "pretrained_eligible": True,
        "pretrained_ready": True, "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        "pretrained_size_bytes": checkpoint.stat().st_size,
        "training_status": "IMPORTED",
    }]}
    previous, selection = _iteration_base(algorithm, "yolo11n.pt", "ultralytics", "v1")
    assert previous is not None
    assert selection["base_version_id"] == "v1"
    assert selection["base_model_kind"] == "pretrained_checkpoint"


def test_batch_progress_never_consumes_the_failure_budget(tmp_path):
    data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [])
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    service.external_integration_enabled = lambda: True
    service.note_download_demand("p", source="test")
    total = 1200
    batch = 20
    for index in range(total // batch):
        remaining = total - batch * (index + 1)
        service.record_weight_download_result("p", {
            "attempted": batch, "downloaded": batch, "failed": 0,
            "storage_failed": 0, "storage_uploaded": 0, "remaining": remaining,
        })
        demand = service.read_download_demand("p")
        if remaining:
            assert demand is not None
            assert demand["state"] == "pending"
            assert demand["failure_attempts"] == 0
    # 60 normal rounds are not retries: the demand is only cleared by completion.
    assert service.read_download_demand("p") is None


def test_real_failures_are_retried_with_a_bound_and_reset_by_progress(tmp_path):
    data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [])
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    service.note_download_demand("p", source="test")
    for attempt in range(1, 7):
        service.record_weight_download_result("p", {
            "attempted": 1, "downloaded": 0, "failed": 1,
            "storage_failed": 0, "remaining": 4,
        })
        demand = service.read_download_demand("p")
        assert demand["failure_attempts"] == attempt
        assert demand["state"] == "pending"
    service.record_weight_download_result("p", {
        "attempted": 1, "downloaded": 0, "failed": 1,
        "storage_failed": 0, "remaining": 4,
    })
    assert service.read_download_demand("p")["state"] == "exhausted"
    # A later sync reopens an exhausted demand instead of staying stuck.
    assert service.note_download_demand("p", source="sync:manual") is True
    reopened = service.read_download_demand("p")
    assert reopened["state"] == "pending" and reopened["failure_attempts"] == 0


def test_storage_retry_registers_a_missing_artifact_and_converges_ready(tmp_path):
    payload = b"outside-cache" * 100
    digest = hashlib.sha256(payload).hexdigest()
    local = tmp_path / "owned" / "model.onnx"
    local.parent.mkdir(parents=True)
    local.write_bytes(payload)
    data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
        _foreign_weight("w-r", "m.onnx", sha=digest, size=len(payload), url=""),
    ])
    repository.patch_version(algorithm_id, "v1", {"external_weights": [{
        "weight_id": "w-r", "file_name": "m.onnx", "file_sha256": digest,
        "file_size": len(payload), "download_status": "DOWNLOADED",
        "local_path": str(local), "local_sha256": digest,
        "asset_status": "STORAGE_FAILED",
    }]}, now="2026-01-02T00:00:00+00:00")
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    fake = _FakeModelService(upload_ok=True)
    service._model_service = lambda: fake
    outcome = service.retry_weight_storage(
        project_id="p", algorithm_id=algorithm_id, version_id="v1", weight_id="w-r",
    )
    assert outcome["ok"] is True and outcome["reason"] == "STORAGE_RETRIED"
    assert fake.ensure_calls and fake.ensure_calls[0]["target"] == "onnx"
    stored = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
    assert stored["storage_status"] == "UPLOADED"
    assert stored["artifact_uploaded"] is True


def test_published_local_model_is_reused_without_downloading(tmp_path):
    import sqlite3
    payload = b"our-own-trained-model" * 50
    digest = hashlib.sha256(payload).hexdigest()
    server, base, state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-pub", "m.pt", sha=digest, size=len(payload), url=base + "/m.pt"),
        ], version_extra={"external_version_id": "9001"})
        database = data / "external_algorithm_publish" / "publications.sqlite3"
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as connection:
            connection.execute(
                "CREATE TABLE external_version_publications ("
                "algorithm_id TEXT, version_id TEXT, external_algo_version_id TEXT, "
                "provider TEXT, project_id TEXT)"
            )
            connection.execute(
                "INSERT INTO external_version_publications VALUES (?,?,?,?,?)",
                ("local-alg", "local-v5", "9001", "CHANG_LIAN", "p"),
            )
            connection.commit()
        (tmp_path / "own.pt").write_bytes(payload)
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        fake = _FakeModelService(upload_ok=True)
        fake.repository.rows["art-own"] = {
            "artifact_id": "art-own", "project_id": "p", "algorithm_id": "local-alg",
            "version_id": "local-v5", "target": "original", "chip_code": "",
            "sha256": digest, "size_bytes": len(payload),
            "storage_status": "UPLOADED", "storage_source_id": "oss-main",
            "object_key": "artifacts/training/own.pt", "source_path": str(tmp_path / "own.pt"),
        }
        fake.repository.list_rows = [fake.repository.rows["art-own"]]
        service._model_service = lambda: fake
        result = service.download_weight(
            project_id="p", algorithm_id=algorithm_id, version_id="v1",
            weight_id="w-pub", allow_private=True,
        )
    finally:
        server.shutdown()
    assert result["reused"] is True
    assert state["requests"] == 0
    stored = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
    assert stored["artifact_id"] == "art-own"
    assert stored["asset_status"] == "REUSED_LOCAL_ASSET"
    assert fake.ensure_calls == []
    (tmp_path / "own.pt").write_bytes(b"X" * len(payload))
    with pytest.raises(PlatformError) as changed:
        service.download_weight(
            project_id="p", algorithm_id=algorithm_id, version_id="v1",
            weight_id="w-pub", allow_private=True,
        )
    assert changed.value.code == "EXTERNAL_WEIGHT_LOCAL_ARTIFACT_CHANGED"


def test_remote_identity_change_during_download_is_not_overwritten(tmp_path):
    import platform_core.external_algorithm_platform as platform_module
    payload = b"downloaded-old-bytes" * 80
    digest = hashlib.sha256(payload).hexdigest()
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-race", "m.pt", sha=digest, size=len(payload), url=base + "/m.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        service._model_service = lambda: _FakeModelService(upload_ok=True)
        original = platform_module.download_weight

        def racing(*args, **kwargs):
            # The sync observes a newer remote digest while the old bytes download.
            repository.patch_version(algorithm_id, "v1", {"external_weights": [{
                "weight_id": "w-race", "file_name": "m.pt", "file_sha256": "b" * 64,
                "file_size": 999, "download_status": "REMOTE_CHANGED", "file_path": base + "/m.pt",
            }]}, now="2026-01-03T00:00:00+00:00")
            return original(*args, **kwargs)

        platform_module.download_weight = racing
        try:
            result = service.download_weight(
                project_id="p", algorithm_id=algorithm_id, version_id="v1",
                weight_id="w-race", allow_private=True,
            )
        finally:
            platform_module.download_weight = original
    finally:
        server.shutdown()
    assert result["superseded"] is True
    stored = repository.read_one(algorithm_id)["versions"][0]["external_weights"][0]
    # The newer remote snapshot survives; the finished older transfer is only an
    # audit fact, never the current asset for the new content.
    assert stored["file_sha256"] == "b" * 64
    assert stored["download_status"] == "REMOTE_CHANGED"
    assert stored["superseded_local_sha256"] == digest
    assert "artifact_id" not in stored


def test_dispatch_recovers_a_committed_sync_without_a_demand(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
    payload = b"recover-me" * 100
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-rec", "m.pt", sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + "/m.pt"),
        ])
        (data / "projects.json").write_text('[{"id": "p"}]', encoding="utf-8")
        (data / "projects" / "p" / "meta.json").write_text("{}", encoding="utf-8")
        repository = TaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts-host")
        service = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
            task_repository_factory=lambda: repository,
            task_artifacts_factory=lambda: artifacts,
        )
        service.external_integration_enabled = lambda: True
        # A committed sync receipt exists, but the demand write never happened.
        operation = service._new_sync_operation("p", "manual")
        service.repository.claim_sync_operation("p", operation)
        from platform_core.external_algorithm_platform import utc_now
        service._update_sync_operation("p", operation["operation_id"], status="success", finished_at=utc_now())
        assert service.read_download_demand("p") is None
        outcome = service.dispatch_weight_downloads(now=__import__("time").time())
        assert outcome["recovered"] == 1
        assert service.read_download_demand("p") is not None
        tasks = repository.list(project_id="p", kinds=[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], limit=10)
        assert len(tasks.items) == 1
    finally:
        server.shutdown()


def test_a_failing_weight_does_not_block_the_healthy_tail(tmp_path):
    data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
        _foreign_weight("w-bad", "bad.pt", sha="a" * 64, size=10, url="http://127.0.0.1:1/bad.pt"),
        _foreign_weight("w-good", "good.pt", sha="b" * 64, size=10, url="http://127.0.0.1:1/good.pt"),
    ])
    checkpoint = data / "external_weight_downloads" / "p.json"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    import json as _json
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    checkpoint.write_text(_json.dumps({"schema_version": 2, "project_id": "p", "completed": {}, "failures": {
        "|".join((service._weight_cache_scope(), algorithm_id, "v1", "w-bad", "a" * 64)): 3,
    }}), encoding="utf-8")
    order = []

    def fake_download(**kwargs):
        order.append(kwargs["weight_id"])
        return {"ok": True, "weight": {"storage_status": "UPLOADED", "local_sha256": "b" * 64}, "version": {}}

    service.download_weight = fake_download
    result = service.download_pending_weights(project_id="p", limit=1, allow_private=True)
    # Budget 1: the repeatedly failing Weight must not consume the only slot.
    assert order == ["w-good"]
    assert result["attempted"] == 1
    assert result["remaining"] >= 1


def test_a_superseded_transfer_is_not_counted_as_progress(tmp_path):
    data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
        _foreign_weight("w-s", "s.pt", sha="c" * 64, size=10, url="http://127.0.0.1:1/s.pt"),
    ])
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    service.download_weight = lambda **_kwargs: {"ok": True, "weight": {}, "superseded": True}
    result = service.download_pending_weights(project_id="p", limit=5, allow_private=True)
    assert result["downloaded"] == 0
    assert result["superseded"] == 1


def test_sync_receipt_recovery_uses_a_watermark_not_a_time_window(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository
    payload = b"late-recovery" * 100
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-late", "m.pt", sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + "/m.pt"),
        ])
        (data / "projects.json").write_text('[{"id": "p"}]', encoding="utf-8")
        (data / "projects" / "p" / "meta.json").write_text("{}", encoding="utf-8")
        repository = TaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts-host")
        service = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
            task_repository_factory=lambda: repository,
            task_artifacts_factory=lambda: artifacts,
        )
        service.external_integration_enabled = lambda: True
        operation = service._new_sync_operation("p", "manual")
        service.repository.claim_sync_operation("p", operation)
        # A receipt older than any fixed window still has to be compensated.
        service._update_sync_operation(
            "p", operation["operation_id"], status="success",
            finished_at="2026-11-01T00:00:00+00:00",
        )
        first = service.dispatch_weight_downloads(now=__import__("time").time())
        assert first["recovered"] == 1
        assert service.read_download_demand("p") is not None
        tasks = repository.list(project_id="p", kinds=[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], limit=10)
        assert len(tasks.items) == 1
        # The consumed watermark stops a second recovery without a time window.
        second = service.dispatch_weight_downloads(now=__import__("time").time())
        assert second["recovered"] == 0
    finally:
        server.shutdown()


def test_failures_accumulate_across_batches_for_the_same_content_only(tmp_path):
    bad = b"bad" * 10
    up = b"up" * 10
    server, base, _state = _weight_bytes_server({"/bad.pt": bad, "/up.pt": up})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-bad", "bad.pt", sha=hashlib.sha256(bad).hexdigest(),
                            size=len(bad), url=base + "/bad.pt"),
            _foreign_weight("w-up", "up.pt", sha=hashlib.sha256(up).hexdigest(),
                            size=len(up), url=base + "/up.pt"),
        ])
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        failing = _FakeModelService(upload_ok=False)

        def download(**kwargs):
            if kwargs["weight_id"] == "w-bad":
                raise RuntimeError("weight endpoint refuses this object")
            return service.__class__.download_weight(service, **kwargs)

        service._model_service = lambda: failing
        service.download_weight = download
        for _ in range(3):
            service.download_pending_weights(project_id="p", limit=2, allow_private=True)
        checkpoint = data / "external_weight_downloads" / "p.json"
        import json as _json
        document = _json.loads(checkpoint.read_text(encoding="utf-8"))
        identity = "|".join((service._weight_cache_scope(), algorithm_id, "v1", "w-bad",
                             hashlib.sha256(bad).hexdigest()))
        assert document["failures"][identity] >= 2
    finally:
        server.shutdown()


def test_a_failed_demand_write_does_not_advance_the_consumed_watermark(tmp_path):
    from platform_core.task_runtime import ArtifactStore, TaskRepository
    payload = b"watermark" * 100
    server, base, _state = _weight_bytes_server({"/m.pt": payload})
    try:
        data, _path, _repository, _algorithm = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-wm", "m.pt", sha=hashlib.sha256(payload).hexdigest(),
                            size=len(payload), url=base + "/m.pt"),
        ])
        (data / "projects.json").write_text('[{"id": "p"}]', encoding="utf-8")
        (data / "projects" / "p" / "meta.json").write_text("{}", encoding="utf-8")
        repository = TaskRepository(tmp_path / "tasks.sqlite3")
        artifacts = ArtifactStore(tmp_path / "artifacts-host")
        service = ExternalAlgorithmPlatformService(
            data_dir=data, secret_store_factory=lambda: MemorySecretStore(),
            task_repository_factory=lambda: repository,
            task_artifacts_factory=lambda: artifacts,
        )
        service.external_integration_enabled = lambda: True
        operation = service._new_sync_operation("p", "manual")
        service.repository.claim_sync_operation("p", operation)
        from platform_core.external_algorithm_platform import utc_now
        service._update_sync_operation("p", operation["operation_id"], status="success", finished_at=utc_now())
        original = service._write_download_demand
        service._write_download_demand = lambda *_a, **_k: None
        blocked = service.dispatch_weight_downloads(now=__import__("time").time())
        assert blocked["recovered"] == 0
        assert not service._sync_consumed_path("p").exists()
        service._write_download_demand = original
        resumed = service.dispatch_weight_downloads(now=__import__("time").time())
        assert resumed["recovered"] == 1
        assert service.read_download_demand("p") is not None
    finally:
        server.shutdown()


def test_budget_one_advances_both_the_download_and_archive_lanes(tmp_path):
    bad = b"bad-lane" * 10
    good = b"good-lane" * 10
    up = b"archived-lane" * 10
    server, base, _state = _weight_bytes_server({"/bad.pt": bad, "/good.pt": good})
    try:
        data, _path, repository, algorithm_id = _external_algorithm_project(tmp_path, [
            _foreign_weight("w-bad", "bad.pt", sha=hashlib.sha256(bad).hexdigest(),
                            size=len(bad), url=base + "/bad.pt"),
            _foreign_weight("w-good", "good.pt", sha=hashlib.sha256(good).hexdigest(),
                            size=len(good), url=base + "/good.pt"),
        ])
        fake = _FakeModelService(upload_ok=True)
        # A weight that is already downloaded but whose archive must be retried.
        local = data / "external_weight_downloads" / "local" / "up.pt"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(up)
        up_sha = hashlib.sha256(up).hexdigest()
        info = local.stat()
        fake.repository.rows["art-up"] = {
            "artifact_id": "art-up", "project_id": "p", "algorithm_id": algorithm_id,
            "version_id": "v1", "target": "original", "chip_code": "",
            "sha256": up_sha, "size_bytes": info.st_size, "storage_status": "FAILED",
            "storage_error": "oss refused", "storage_source_id": "oss-main",
            "object_key": "artifacts/training/up.pt", "source_path": str(local),
        }
        weights = repository.read_one(algorithm_id)["versions"][0]["external_weights"]
        weights.append({
            "weight_id": "w-up", "file_name": "up.pt", "file_sha256": up_sha,
            "file_size": info.st_size, "download_status": "DOWNLOADED",
            "local_path": str(local), "local_sha256": up_sha,
            "local_verified_size": info.st_size, "local_verified_mtime_ns": info.st_mtime_ns,
            "artifact_id": "art-up", "storage_status": "FAILED",
        })
        repository.patch_version(algorithm_id, "v1", {"external_weights": weights},
                                 now="2026-01-04T00:00:00+00:00")
        service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
        service._model_service = lambda: fake
        original = service.__class__.download_weight

        def download(**kwargs):
            if kwargs["weight_id"] == "w-bad":
                raise RuntimeError("this object is permanently refused")
            return original(service, **kwargs)

        service.download_weight = download
        seen = {"retried": 0, "downloaded": 0}
        for _ in range(4):
            outcome = service.download_pending_weights(project_id="p", limit=1, allow_private=True)
            seen["retried"] += int(outcome.get("storage_retried") or 0)
            seen["downloaded"] += int(outcome.get("downloaded") or 0)
        # With one slot per batch, the archive lane and the download lane both ran:
        # neither a permanently failing download nor a pending archive owns it.
        assert seen["retried"] >= 1
        assert seen["downloaded"] >= 1
        assert fake.retry_calls
        import json as _json
        failures = _json.loads(
            (data / "external_weight_downloads" / "p.json").read_text(encoding="utf-8")
        )["failures"]
        bad_identity = "|".join((service._weight_cache_scope(), algorithm_id, "v1", "w-bad",
                                 hashlib.sha256(bad).hexdigest()))
        assert failures[bad_identity] >= 1
    finally:
        server.shutdown()


def test_version_qualification_survives_an_unchanged_resync():
    from platform_core.external_algorithm_platform import (
        _merge_remote_weight_state,
        _version_qualification_invalidation,
    )
    version = {"pretrained_source_weight_id": "w1"}
    existing = [{"weight_id": "w1", "file_sha256": "a" * 64,
                 "download_status": "DOWNLOADED", "pretrained_ready": True}]
    incoming = [{"weight_id": "w1", "file_sha256": "a" * 64}]
    merged = _merge_remote_weight_state(incoming, existing)
    assert _version_qualification_invalidation(version, merged) == {}
    assert merged[0]["pretrained_ready"] is True


def test_version_qualification_dies_when_the_remote_pt_content_changes():
    from platform_core.external_algorithm_platform import (
        _merge_remote_weight_state,
        _version_qualification_invalidation,
    )
    version = {"pretrained_source_weight_id": "w1", "pretrained_ready": True}
    existing = [{"weight_id": "w1", "file_sha256": "a" * 64,
                 "download_status": "DOWNLOADED", "pretrained_ready": True}]
    incoming = [{"weight_id": "w1", "file_sha256": "b" * 64}]
    merged = _merge_remote_weight_state(incoming, existing)
    invalidation = _version_qualification_invalidation(version, merged)
    assert invalidation["pretrained_ready"] is False
    assert invalidation["pretrained_eligible"] is False
    assert invalidation["qualification_invalidated_reason"] == "remote_content_changed"


def test_version_qualification_dies_when_the_pt_is_withdrawn():
    from platform_core.external_algorithm_platform import (
        _merge_remote_weight_state,
        _version_qualification_invalidation,
    )
    version = {"pretrained_source_weight_id": "w1"}
    existing = [{"weight_id": "w1", "file_sha256": "a" * 64,
                 "download_status": "DOWNLOADED", "pretrained_ready": True}]
    merged = _merge_remote_weight_state([], existing)
    invalidation = _version_qualification_invalidation(version, merged)
    assert invalidation["qualification_invalidated_reason"] == "remote_weight_unobserved"
    assert invalidation["qualification_recoverable"] is True


def test_an_invalidated_pt_cannot_be_chosen_as_a_conversion_source(tmp_path):
    from platform_core.conversion_management_service import (
        ConversionManagementService,
    )
    data, path, repository, algorithm_id = _external_algorithm_project(tmp_path, [], version_extra={
        "pretrained_eligible": False,
        "pretrained_ready": False,
        "source_type": "EXTERNAL_IMPORT",
        "training_status": "IMPORTED",
        "qualification_invalidated_reason": "remote_content_changed",
    })
    version = next(row for row in repository.read_one(algorithm_id)["versions"] if row["id"] == "v1")
    assert version["qualification_invalidated_reason"] == "remote_content_changed"
    # The public source list must not offer an invalidated external PT.
    service = ConversionManagementService.__new__(ConversionManagementService)
    service.dependencies = type("D", (), {
        "get_project": staticmethod(lambda _pid: None),
        "algorithm_repository": staticmethod(lambda _pid: repository),
        "list_models_internal": staticmethod(lambda _pid: []),
        "list_algorithms_internal": staticmethod(lambda _pid: repository.read_all()),
    })()
    items = service._deploy_source_models("p")
    assert not [row for row in items if "新畅联历史PT" in str(row.get("label") or "")]


def _two_versions(tmp_path, extras, weights=None):
    data, path, repository, algorithm_id = _external_algorithm_project(tmp_path, weights or [])
    rows = [
        {"id": "v5", "version_name": "v5", "version_no": "5.0.0", "training_status": "SUCCEEDED",
         "artifact_verified": True, "trainable": True, "framework": "ultralytics",
         "stored_path": str(tmp_path / "v5.pt")},
        {**{"id": "v6", "version_name": "v6", "version_no": "6.0.0"}, **extras},
    ]
    repository.patch_version(algorithm_id, "v1", {"version_name": "v1"}, now="2026-01-05T00:00:00+00:00")
    import pathlib
    (pathlib.Path(rows[0]["stored_path"])).write_bytes(b"v5-weights")
    for row in rows:
        try:
            repository.attach_version(algorithm_id, row, make_current=False)
        except Exception:
            repository.patch_version(algorithm_id, row["id"], row, now="2026-01-05T00:00:00+00:00")
    return data, repository, algorithm_id


def test_base_resolution_without_history_asks_for_the_mother_model(tmp_path):
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    from platform_core.algorithm_repository import open_algorithm_repository
    data = tmp_path / "empty"
    path = data / "projects" / "p" / "algorithms.json"
    path.parent.mkdir(parents=True)
    save_algorithms(path, [])
    mirror_products_to_algorithms(
        algorithms_path=path, products=[{"productId": "p1", "productName": "p"}],
        categories=[], analyses_by_product={"p1": [{"analysisId": "a1"}]},
        synced_at="2026-01-01T00:00:00+00:00",
    )
    algorithm_id = next(
        row["id"] for row in open_algorithm_repository(path).read_all()
        if row.get("external_product_id") == "p1"
    )
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    result = service.resolve_training_base(project_id="p", algorithm_id=algorithm_id)
    assert result["latest_version"] is None
    assert result["blocked_reason"] == "NO_HISTORY"


def test_base_resolution_prefers_the_newest_ready_external_pt(tmp_path):
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    data, repository, algorithm_id = _two_versions(tmp_path, {
        "source_type": "EXTERNAL_IMPORT", "model_origin": "external_import",
        "pretrained_eligible": True, "pretrained_ready": True,
    })
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    result = service.resolve_training_base(project_id="p", algorithm_id=algorithm_id)
    assert result["latest_version"]["version_id"] == "v6"
    assert result["effective_base_version"]["version_id"] == "v6"
    assert result["blocked_reason"] == ""


def test_base_resolution_blocks_instead_of_downgrading_to_the_older_version(tmp_path):
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    data, repository, algorithm_id = _two_versions(tmp_path, {
        "source_type": "EXTERNAL_IMPORT", "model_origin": "external_import",
        "pretrained_eligible": False, "pretrained_ready": False,
        "external_weights": [{"weight_id": "w9", "download_status": "REMOTE_ONLY"}],
    })
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    result = service.resolve_training_base(project_id="p", algorithm_id=algorithm_id)
    assert result["latest_version"]["version_id"] == "v6"
    assert result["latest_trainable_version"]["version_id"] == "v5"
    assert result["effective_base_version"] is None
    assert result["blocked_reason"] == "LATEST_NOT_TRAINABLE"
    assert "PT_NOT_READY" in result["latest_block_detail"]


def test_base_resolution_keeps_the_local_newest_version_when_it_is_ahead(tmp_path):
    from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
    data, repository, algorithm_id = _two_versions(tmp_path, {
        "source_type": "EXTERNAL_IMPORT", "model_origin": "external_import",
        "pretrained_ready": True, "pretrained_eligible": True,
    })
    # Local v7 is newer than the imported v6.
    repository.attach_version(algorithm_id, {
        "id": "v7", "version_name": "v7", "version_no": "7.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics", "stored_path": str(tmp_path / "v7.pt"),
    }, make_current=False)
    (tmp_path / "v7.pt").write_bytes(b"v7-weights")
    service = ExternalAlgorithmPlatformService(data_dir=data, secret_store_factory=lambda: MemorySecretStore())
    result = service.resolve_training_base(project_id="p", algorithm_id=algorithm_id)
    assert result["latest_version"]["version_id"] == "v7"
    assert result["effective_base_version"]["version_id"] == "v7"


def test_unobserved_weight_absence_on_a_truncated_pass_is_not_a_withdrawal():
    from platform_core.external_algorithm_platform import (
        _merge_remote_weight_state,
        _version_qualification_invalidation,
    )
    version = {"pretrained_source_weight_id": "w1"}
    existing = [{"weight_id": "w1", "file_sha256": "a" * 64,
                 "download_status": "DOWNLOADED", "remote_visibility": "OBSERVED"}]
    merged = _merge_remote_weight_state([], existing, snapshot_complete=False)
    assert merged[0]["remote_visibility"] == "OBSERVED"
    assert merged[0].get("remote_snapshot_incomplete") is True
    assert _version_qualification_invalidation(version, merged) == {}


def test_unobserved_weight_on_a_complete_pass_pauses_but_stays_recoverable():
    from platform_core.external_algorithm_platform import (
        _merge_remote_weight_state,
        _version_qualification_invalidation,
    )
    version = {"pretrained_source_weight_id": "w1"}
    existing = [{"weight_id": "w1", "file_sha256": "a" * 64,
                 "download_status": "DOWNLOADED", "remote_visibility": "OBSERVED"}]
    merged = _merge_remote_weight_state([], existing, snapshot_complete=True)
    invalidation = _version_qualification_invalidation(version, merged)
    assert invalidation["pretrained_ready"] is False
    assert invalidation["qualification_invalidated_reason"] == "remote_weight_unobserved"
    # Absence is not proven deletion: the evidence needed to re-admit survives.
    assert invalidation["qualification_recoverable"] is True
def test_uat02_sync_worker(tmp_path, monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile
    from platform_core import mother_model_assets
    from platform_core.algorithm_repository import open_algorithm_repository
    from platform_core.conversion_management_service import ConversionManagementService
    from platform_core.model_artifacts import ModelArtifactConfigPayload
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository, TaskStatus, WorkerContext
    from platform_core.external_weight_tasks import ExternalWeightDownloadHandler

    buffer = BytesIO()
    with ZipFile(buffer, "w") as checkpoint:
        checkpoint.writestr("archive/data.pkl", b"isolated-pinned-archive" * 100)
    pt = buffer.getvalue()
    digest = hashlib.sha256(pt).hexdigest()
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT", {"best.pt": (len(pt), digest)})
    objects = {"/best.pt": pt, "/model.onnx": b"onnx", "/model.rknn": b"rockchip", "/model.bmodel": b"sophon"}
    served = dict(objects)
    server, base, http = _weight_bytes_server(served)
    remote_changes = {}
    withdrawn = set()
    products = ("p1", "p2")
    versions = ("2.9", "2.10")

    class Client(FakeChangLianClient):
        def products(self, **_filters):
            return {"data": [self.product_info(pid)["data"] for pid in products]}

        def product_info(self, product_id):
            return {"data": {"productId": product_id, "productName": product_id,
                             "categoryId": "c1", "status": 1, "productType": 3}}

        def analyses(self, product_id):
            return {"data": [self.analysis_info(product_id)["data"]]}

        def analysis_info(self, analysis_id):
            return {"data": {"analysisId": analysis_id, "productId": analysis_id,
                             "analysisName": "视觉分析", "analysisType": 1, "status": 1}}

        def version_list_by_product(self, product_id):
            return {"data": [{"algoVersionId": f"{product_id}-{number}", "productId": product_id,
                              "versionNo": number, "versionName": number, "analysisId": product_id}
                             for number in versions]}

        def weight_list_by_version(self, version_id):
            paths = objects if version_id == "p1-2.10" else {"/best.pt": pt}
            rows = [
                {"weightId": f"{version_id}-{list(objects).index(path)}", "algoVersionId": version_id, "fileName": path[1:],
                 "filePath": base + path, "fileSize": len(payload), "fileSha256": hashlib.sha256(payload).hexdigest(),
                 "chipCode": "rk3588" if path.endswith(".rknn") else "",
                 "createTime": "2026-11-30T02:00:00Z"}
                for path, payload in paths.items()
            ]
            if version_id == "p1-2.10":
                rows.append({**rows[1], "weightId": "p1-2.10-4", "fileName": "alias.onnx"})
            return {"data": [{**row, **remote_changes.get(row["weightId"], {})}
                             for row in rows if row["weightId"] not in withdrawn]}

    data = tmp_path / "data"
    algorithms_path = data / "projects" / "p" / "algorithms.json"
    algorithms_path.parent.mkdir(parents=True)
    save_algorithms(algorithms_path, [])
    tasks = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "task-artifacts")
    secrets = MemorySecretStore()
    service = ExternalAlgorithmPlatformService(
        data_dir=data, secret_store_factory=lambda: secrets, client_factory=Client,
        task_repository_factory=lambda: tasks, task_artifacts_factory=lambda: artifacts,
    )
    service.save(ExternalPlatformConfigPayload(
        mode="external", provider="changlian", base_url="https://changlian.example",
        access_key="fixture", access_secret="fixture",
    ))
    model_service = service._model_service()
    model_service.save_config(ModelArtifactConfigPayload(storage_source_id="default_local", auto_upload_enabled=True))
    monkeypatch.setattr(service, "_resolve_weight_url", lambda url: (url, url.startswith(base + "/")))
    handler = ExternalWeightDownloadHandler(data)
    monkeypatch.setattr(handler, "_service", lambda: service)
    try:
        result = service.sync(project_id="p", algorithms_path=algorithms_path)
        assert result["ok"] is True
        repo = open_algorithm_repository(algorithms_path)
        rows = repo.read_all()
        assert len(rows) == 2
        assert all(len(row["versions"]) == 2 for row in rows)
        assert all(not version.get("pretrained_ready") for row in rows for version in row["versions"])
        assert service.read_download_demand("p")["state"] == "dispatched"
        lease = tasks.claim_next("isolated-worker", [TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], {"external.weight.download"})
        assert lease is not None
        assert tasks.claim_next("duplicate-worker", [TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], {"external.weight.download"}) is None
        context = WorkerContext(lease.task, lease, tasks, artifacts)
        status, ref, *_ = handler.run(context)
        assert status == TaskStatus.SUCCEEDED, artifacts.read_json(lease.task.task_id, ref)
        assert handler.recover(context)[:2] == (status, ref)
        assert http["requests"] == 8
        tasks.finish(lease.task.task_id, lease.lease_token, status, ref)
        artifact_ids = set()
        for row in repo.read_all():
            assert service.resolve_training_base(project_id="p", algorithm_id=row["id"])["effective_base_version"]["version_no"] == "2.10"
            for version in row["versions"]:
                weight_id = f"{version['external_version_id']}-0"
                weights = {weight["weight_id"]: weight for weight in version["external_weights"]}
                assert version["pretrained_source_weight_id"] == weight_id
                assert version["pretrained_sha256"] == digest
                assert version["pretrained_ready"] is True
                assert weights[weight_id]["pretrained_security_source"] == "trusted_official"
                assert all(identity.startswith(version["external_version_id"] + "-") for identity in weights)
                for identity, weight in weights.items():
                    artifact = model_service.repository.get(weight["artifact_id"])
                    assert (artifact["project_id"], artifact["algorithm_id"], artifact["version_id"]) == ("p", row["id"], version["id"])
                    assert identity in {
                        binding["external_weight_id"] for binding in artifact["metadata"]["external_weight_bindings"].values()
                    }
                    assert artifact["metadata"]["external_version_id"] == version["external_version_id"]
                    assert artifact["metadata"]["cache_scope"]
                    artifact_ids.add(artifact["artifact_id"])
        assert len(artifact_ids) == 7
        assert service.sync(project_id="p", algorithms_path=algorithms_path)["ok"] is True
        assert service.weight_download_plan(project_id="p")["needs"] == []
        assert http["requests"] == 8
        p1 = next(row for row in repo.read_all() if row["external_product_id"] == "p1")
        version = next(row for row in p1["versions"] if row["version_no"] == "2.10")
        conversion = ConversionManagementService.__new__(ConversionManagementService)
        from types import SimpleNamespace
        conversion.dependencies = SimpleNamespace(algorithm_repository=lambda _pid: repo)
        conversion._delivery_model_artifact_service = lambda: model_service
        imported = conversion.external_conversion_imports("p", algorithm_id=p1["id"], version_id=version["id"])
        assert imported["total"] == 4
        assert {row["target"] for row in imported["items"]} == {"onnx", "rockchip", "sophon"}
        assert {row["external_weight_id"] for row in imported["items"]} == {f"p1-2.10-{index}" for index in range(1, 5)}
        assert all(row["source"] == "changlian_import" and row["available"] for row in imported["items"])
        assert all(row["external_created_at"] == "2026-11-30T02:00:00Z" for row in imported["items"])
        assert len({row["id"] for row in imported["items"] if row["target"] == "onnx"}) == 1
        withdrawn.add("p1-2.10-4")
        assert service.sync(project_id="p", algorithms_path=algorithms_path)["ok"] is True
        projected = conversion.external_conversion_imports("p", algorithm_id=p1["id"], version_id=version["id"])
        by_weight = {row["external_weight_id"]: row for row in projected["items"]}
        assert by_weight["p1-2.10-4"]["current_status"] == "HISTORICAL"
        assert by_weight["p1-2.10-4"]["available"] is False
        assert by_weight["p1-2.10-1"]["current_status"] == "CURRENT"
        assert by_weight["p1-2.10-1"]["available"] is True
        withdrawn.add("p1-2.10-0")
        assert service.sync(project_id="p", algorithms_path=algorithms_path)["ok"] is True
        assert service.resolve_training_base(project_id="p", algorithm_id=p1["id"])["effective_base_version"] is None
        withdrawn.clear()
        assert service.sync(project_id="p", algorithms_path=algorithms_path)["ok"] is True
        assert service.resolve_training_base(project_id="p", algorithm_id=p1["id"])["effective_base_version"] is None
        recheck = tasks.claim_next("isolated-worker", [TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], {"external.weight.download"})
        assert recheck is not None
        recheck_status, recheck_ref, *_ = handler.run(WorkerContext(recheck.task, recheck, tasks, artifacts))
        assert recheck_status == TaskStatus.SUCCEEDED
        tasks.finish(recheck.task.task_id, recheck.lease_token, recheck_status, recheck_ref)
        assert service.resolve_training_base(project_id="p", algorithm_id=p1["id"])["effective_base_version"]["version_no"] == "2.10"
        assert http["requests"] == 8

        # A provider snapshot without the old digest must not borrow it, even
        # when the Weight ID is unchanged. The newest version blocks fallback.
        changed_url = "/new.pt"
        served[changed_url] = b"new but invalid checkpoint"
        remote_changes["p1-2.10-0"] = {
            "filePath": base + changed_url, "fileSize": len(served[changed_url]), "fileSha256": "",
        }
        remote_changes["p1-2.10-3"] = {"fileSha256": ""}
        assert service.sync(project_id="p", algorithms_path=algorithms_path)["ok"] is True
        current = service.external_weights(project_id="p", algorithm_id=p1["id"], version_id=version["id"])
        active_weight = next(row for row in current if row["weight_id"] == "p1-2.10-0")
        assert active_weight["processing_status"] == "REMOTE_CHANGED"
        assert not active_weight.get("file_sha256") and not active_weight.get("artifact_id")
        blocked = service.resolve_training_base(project_id="p", algorithm_id=p1["id"])
        assert blocked["effective_base_version"] is None
        assert blocked["latest_trainable_version"]["version_no"] == "2.9"
        next_lease = tasks.claim_next("isolated-worker", [TaskKind.EXTERNAL_WEIGHT_DOWNLOAD], {"external.weight.download"})
        assert next_lease is not None
        handler.run(WorkerContext(next_lease.task, next_lease, tasks, artifacts))
        assert http["requests"] == 10 and changed_url in http["paths"][8:]
        current = service.external_weights(project_id="p", algorithm_id=p1["id"], version_id=version["id"])
        active_weight = next(row for row in current if row["weight_id"] == "p1-2.10-0")
        assert active_weight["download_status"] == "DOWNLOADED"
        assert active_weight["remote_sha256_verified"] is False and active_weight["pretrained_ready"] is False
        assert service.resolve_training_base(project_id="p", algorithm_id=p1["id"])["effective_base_version"] is None
        projected = conversion.external_conversion_imports("p", algorithm_id=p1["id"], version_id=version["id"], target="sophon")
        assert projected["total"] == 1
        assert projected["items"][0]["current_status"] == "CONTENT_UNVERIFIED"
        assert projected["items"][0]["available"] is False
    finally:
        server.shutdown()
        server.server_close()
