from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Literal, Mapping, Optional
from urllib.parse import urljoin, urlparse

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from filelock import FileLock, Timeout
from pydantic import BaseModel, Field

from .compute_platform_catalog import compute_platform_catalog
from .algorithms import _version_sort_key, is_trainable_version, list_algorithms
from .annotations import atomic_write_json
from .errors import PlatformError
from .integration_audit import IntegrationAuditRepository, redact
from .performance_diagnostics import measure
from .secrets import SecretCredentialStore, secret_ref
from .algorithm_repository import open_algorithm_repository
from .external_weight_identity import (
    WEIGHT_ROLE_CONVERSION,
    WEIGHT_ROLE_PT,
    classify_external_weight,
    visible_pt_weight_ids as _visible_pt_weight_ids,
    weight_file_suffix,
)
from .external_weight_download import (
    WeightDownloadError,
    _sha256_file,
    content_identity,
    download_weight,
    legacy_cache_root,
)
from .pt_model_inspection import PTInspectionError, inspect_pt_checkpoint


PROVIDER_LOCAL = "LOCAL"
PROVIDER_CHANGLIAN = "CHANG_LIAN"
SOURCE_LOCAL = "LOCAL"
SOURCE_EXTERNAL = "EXTERNAL"
CONFIG_SCHEMA_VERSION = 2
CACHE_SCHEMA_VERSION = 1
MAX_SYNC_HISTORY = 100
SYNC_OPERATION_SCHEMA_VERSION = 1
SYNC_OPERATION_ACTIVE_STATUSES = frozenset({"queued", "running"})
# Kept only for config/API backward compatibility. Automatic master-data sync
# is schedule-owned by AUTO_SYNC_SCHEDULE_LOCAL_TIMES, not interval-owned.
DEFAULT_AUTO_SYNC_INTERVAL_SECONDS = 60
AUTO_SYNC_TIMEZONE_NAME = "Asia/Shanghai"
AUTO_SYNC_TIMEZONE = timezone(timedelta(hours=8), name=AUTO_SYNC_TIMEZONE_NAME)
AUTO_SYNC_SCHEDULE_LOCAL_TIMES = ("08:00", "12:00", "15:00")
# Time budget for one product's read-only provider training eligibility check.
EXTERNAL_TRAINING_PREFLIGHT_BUDGET_SECONDS = 8.0

CHANG_LIAN_API_DOCUMENTS: tuple[dict[str, str], ...] = (
    {"key":"login_method","group":"登录验证","title":"登录方法","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/439653047e0.md","status":"reference","method":"POST","path":"/login","auth":"human_login"},
    {"key":"auth_token","group":"应用鉴权","title":"内部应用鉴权获取Token","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515307570e0.md","status":"wired","method":"POST","path":"/internal/auth/token","auth":"application_signature"},
    {"key":"auth_test_sign","group":"应用鉴权","title":"内部应用签名测试","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515307571e0.md","status":"wired","method":"POST","path":"/internal/auth/test-sign","auth":"application_signature"},
    {"key":"auth_logout","group":"应用鉴权","title":"内部应用登出","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515307572e0.md","status":"wired","method":"POST","path":"/internal/auth/logout","auth":"bearer"},
    {"key":"weight_edit","group":"算法权重文件管理","title":"修改算法权重文件","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837707e0.md","status":"wired","method":"POST","path":"/internal/algorithm/algorithm-weight/edit","auth":"bearer"},
    {"key":"weight_add","group":"算法权重文件管理","title":"新增算法权重文件","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837708e0.md","status":"wired","method":"POST","path":"/internal/algorithm/algorithm-weight/add","auth":"bearer"},
    {"key":"weight_remove","group":"算法权重文件管理","title":"删除算法权重文件","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837709e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-weight/remove/{weightIds}","auth":"bearer"},
    {"key":"weight_list","group":"算法权重文件管理","title":"查询算法权重文件列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837710e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-weight/list","auth":"bearer"},
    {"key":"weight_list_by_version","group":"算法权重文件管理","title":"查询某算法版本下全部算法权重文件(含算力环境名称/编号)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837711e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}","auth":"bearer"},
    {"key":"weight_list_by_product","group":"算法权重文件管理","title":"按算法产品查询算法权重文件(算法调度用)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837712e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-weight/listByProduct/{productId}","auth":"bearer"},
    {"key":"weight_detail","group":"算法权重文件管理","title":"查询算法权重文件详细信息","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837713e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-weight/getInfo/{weightId}","auth":"bearer"},
    {"key":"version_edit","group":"算法版本管理","title":"修改算法版本","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837714e0.md","status":"wired","method":"POST","path":"/internal/algorithm/algorithm-version/edit","auth":"bearer"},
    {"key":"version_add","group":"算法版本管理","title":"新增算法版本","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837715e0.md","status":"wired","method":"POST","path":"/internal/algorithm/algorithm-version/add","auth":"bearer"},
    {"key":"version_remove","group":"算法版本管理","title":"删除算法版本(同时删除其下全部算法权重文件)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837716e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/remove/{algoVersionIds}","auth":"bearer"},
    {"key":"version_list","group":"算法版本管理","title":"查询算法版本列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837717e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/list","auth":"bearer"},
    {"key":"version_list_by_product","group":"算法版本管理","title":"查询某算法产品下全部算法版本(含权重文件数量)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837718e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/listByProduct/{productId}","auth":"bearer"},
    {"key":"version_list_by_analysis","group":"算法版本管理","title":"查询某分析方式下全部算法版本(含权重文件数量)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837719e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/listByAnalysis/{analysisId}","auth":"bearer"},
    {"key":"version_list_all","group":"算法版本管理","title":"查询算法版本列表(不分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837720e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/listAll","auth":"bearer"},
    {"key":"version_detail","group":"算法版本管理","title":"查询算法版本详细信息","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837721e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-version/getInfo/{algoVersionId}","auth":"bearer"},
    {"key":"product_list","group":"算法产品管理","title":"查询算法产品列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837722e0.md","status":"wired","method":"GET","path":"/internal/algorithm/product-ai/list","auth":"bearer"},
    {"key":"product_list_all","group":"算法产品管理","title":"查询算法产品列表(不分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837723e0.md","status":"wired","method":"GET","path":"/internal/algorithm/product-ai/listAll","auth":"bearer"},
    {"key":"product_detail","group":"算法产品管理","title":"查询算法产品详细信息","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837724e0.md","status":"wired","method":"GET","path":"/internal/algorithm/product-ai/getInfo/{productId}","auth":"bearer"},
    {"key":"analysis_list","group":"算法产品分析方式管理","title":"查询分析方式列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837725e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-analysis/list","auth":"bearer"},
    {"key":"analysis_list_by_product","group":"算法产品分析方式管理","title":"查询某算法产品下全部分析方式(含关联明细)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837726e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-analysis/listByProduct/{productId}","auth":"bearer"},
    {"key":"analysis_list_all","group":"算法产品分析方式管理","title":"查询分析方式列表(不分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837727e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-analysis/listAll","auth":"bearer"},
    {"key":"analysis_detail","group":"算法产品分析方式管理","title":"查询分析方式详细信息(含关联明细)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837728e0.md","status":"wired","method":"GET","path":"/internal/algorithm/algorithm-analysis/getInfo/{analysisId}","auth":"bearer"},
    {"key":"compute_list","group":"算力环境管理","title":"查询算力环境列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837729e0.md","status":"wired","method":"GET","path":"/internal/base/compute-platform/list","auth":"bearer"},
    {"key":"compute_list_all","group":"算力环境管理","title":"查询算力环境列表(不分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837730e0.md","status":"wired","method":"GET","path":"/internal/base/compute-platform/listAll","auth":"bearer"},
    {"key":"category_tree","group":"算法品目管理","title":"查询算法品目树(父节点含所有子节点数量)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837731e0.md","status":"wired","method":"GET","path":"/internal/base/category/tree","auth":"bearer"},
    {"key":"category_list","group":"算法品目管理","title":"查询算法品目列表(分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837732e0.md","status":"wired","method":"GET","path":"/internal/base/category/list","auth":"bearer"},
    {"key":"category_list_all","group":"算法品目管理","title":"查询算法品目列表(不分页)","doc_url":"https://s.apifox.cn/c5c8b6af-b230-4873-8094-717498d6b5b6/515837733e0.md","status":"wired","method":"GET","path":"/internal/base/category/listAll","auth":"bearer"},
)


def changlian_api_documents() -> list[Dict[str, str]]:
    return [dict(item) for item in CHANG_LIAN_API_DOCUMENTS]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_path(value: Any, fallback: str = "") -> str:
    text = str(value or fallback).strip()
    if text and not text.startswith("/"):
        text = "/" + text
    return text


LEGACY_CHANGLIAN_ENDPOINTS: Dict[str, str] = {
    "/algorithm-category/tree": "/internal/base/category/tree",
    "/internal/base/algorithm-category/tree": "/internal/base/category/tree",
    "/algorithm-product/listAll": "/internal/algorithm/product-ai/listAll",
    "/internal/algorithm/algorithm-product/listAll": "/internal/algorithm/product-ai/listAll",
    "/algorithm-product-analysis/listByProduct/{productId}": "/internal/algorithm/algorithm-analysis/listByProduct/{productId}",
    "/internal/algorithm/algorithm-product-analysis/listByProduct/{productId}": "/internal/algorithm/algorithm-analysis/listByProduct/{productId}",
    "/compute-platform/listAll": "/internal/base/compute-platform/listAll",
    "/algorithm-version/add": "/internal/algorithm/algorithm-version/add",
    "/algorithm-version/listByProduct/{productId}": "/internal/algorithm/algorithm-version/listByProduct/{productId}",
    "/algorithm-weight/add": "/internal/algorithm/algorithm-weight/add",
    "/algorithm-weight/listByVersion/{algoVersionId}": "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}",
}


def _canonical_endpoint_path(value: Any, fallback: str) -> str:
    path = _clean_path(value, fallback)
    return LEGACY_CHANGLIAN_ENDPOINTS.get(path, path)


@dataclass(frozen=True)
class ChangLianEndpoints:
    """Canonical 新畅联 internal API contract extracted from the official OpenAPI compilation."""

    test_sign: str = "/internal/auth/test-sign"
    token: str = "/internal/auth/token"
    logout: str = "/internal/auth/logout"

    category_tree: str = "/internal/base/category/tree"
    category_list: str = "/internal/base/category/list"
    category_list_all: str = "/internal/base/category/listAll"

    product_list_page: str = "/internal/algorithm/product-ai/list"
    product_list: str = "/internal/algorithm/product-ai/listAll"
    product_detail: str = "/internal/algorithm/product-ai/getInfo/{productId}"

    analysis_list_page: str = "/internal/algorithm/algorithm-analysis/list"
    analysis_by_product: str = "/internal/algorithm/algorithm-analysis/listByProduct/{productId}"
    analysis_list_all: str = "/internal/algorithm/algorithm-analysis/listAll"
    analysis_detail: str = "/internal/algorithm/algorithm-analysis/getInfo/{analysisId}"

    compute_platform_list_page: str = "/internal/base/compute-platform/list"
    compute_platform_list: str = "/internal/base/compute-platform/listAll"

    version_edit: str = "/internal/algorithm/algorithm-version/edit"
    version_create: str = "/internal/algorithm/algorithm-version/add"
    version_remove: str = "/internal/algorithm/algorithm-version/remove/{algoVersionIds}"
    version_list_page: str = "/internal/algorithm/algorithm-version/list"
    version_list_by_product: str = "/internal/algorithm/algorithm-version/listByProduct/{productId}"
    version_list_by_analysis: str = "/internal/algorithm/algorithm-version/listByAnalysis/{analysisId}"
    version_list_all: str = "/internal/algorithm/algorithm-version/listAll"
    version_detail: str = "/internal/algorithm/algorithm-version/getInfo/{algoVersionId}"

    weight_edit: str = "/internal/algorithm/algorithm-weight/edit"
    weight_create: str = "/internal/algorithm/algorithm-weight/add"
    weight_remove: str = "/internal/algorithm/algorithm-weight/remove/{weightIds}"
    weight_list_page: str = "/internal/algorithm/algorithm-weight/list"
    weight_list_by_version: str = "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}"
    weight_list_by_product: str = "/internal/algorithm/algorithm-weight/listByProduct/{productId}"
    weight_detail: str = "/internal/algorithm/algorithm-weight/getInfo/{weightId}"

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any] | None) -> "ChangLianEndpoints":
        data = dict(value or {})
        defaults = cls()
        return cls(**{
            field_name: _canonical_endpoint_path(data.get(field_name), getattr(defaults, field_name))
            for field_name in defaults.__dataclass_fields__
        })


DEFAULT_CONFIG: Dict[str, Any] = {
    "schema_version": CONFIG_SCHEMA_VERSION,
    "mode": "local",
    # No network is authorized merely because an old copied config says external.
    "mode_confirmed_at": None,
    "provider": "changlian",
    "base_url": "",
    "auto_sync_enabled": False,
    "auto_sync_interval_seconds": DEFAULT_AUTO_SYNC_INTERVAL_SECONDS,
    "auto_publish_enabled": False,
    "credential_ref": secret_ref("external-platform", "changlian"),
    "endpoints": asdict(ChangLianEndpoints()),
    "updated_at": None,
}


class EndpointPayload(BaseModel):
    test_sign: str = ChangLianEndpoints.test_sign
    token: str = ChangLianEndpoints.token
    logout: str = ChangLianEndpoints.logout
    category_tree: str = ChangLianEndpoints.category_tree
    category_list: str = ChangLianEndpoints.category_list
    category_list_all: str = ChangLianEndpoints.category_list_all
    product_list_page: str = ChangLianEndpoints.product_list_page
    product_list: str = ChangLianEndpoints.product_list
    product_detail: str = ChangLianEndpoints.product_detail
    analysis_list_page: str = ChangLianEndpoints.analysis_list_page
    analysis_by_product: str = ChangLianEndpoints.analysis_by_product
    analysis_list_all: str = ChangLianEndpoints.analysis_list_all
    analysis_detail: str = ChangLianEndpoints.analysis_detail
    compute_platform_list_page: str = ChangLianEndpoints.compute_platform_list_page
    compute_platform_list: str = ChangLianEndpoints.compute_platform_list
    version_edit: str = ChangLianEndpoints.version_edit
    version_create: str = ChangLianEndpoints.version_create
    version_remove: str = ChangLianEndpoints.version_remove
    version_list_page: str = ChangLianEndpoints.version_list_page
    version_list_by_product: str = ChangLianEndpoints.version_list_by_product
    version_list_by_analysis: str = ChangLianEndpoints.version_list_by_analysis
    version_list_all: str = ChangLianEndpoints.version_list_all
    version_detail: str = ChangLianEndpoints.version_detail
    weight_edit: str = ChangLianEndpoints.weight_edit
    weight_create: str = ChangLianEndpoints.weight_create
    weight_remove: str = ChangLianEndpoints.weight_remove
    weight_list_page: str = ChangLianEndpoints.weight_list_page
    weight_list_by_version: str = ChangLianEndpoints.weight_list_by_version
    weight_list_by_product: str = ChangLianEndpoints.weight_list_by_product
    weight_detail: str = ChangLianEndpoints.weight_detail


class ChangLianVersionMutationPayload(BaseModel):
    algoVersionId: int | str | None = None
    analysisId: int | str | None = None
    productId: int | str | None = None
    versionName: str = ""
    versionNo: str = ""


class ChangLianWeightMutationPayload(BaseModel):
    weightId: int | str | None = None
    algoVersionId: int | str | None = None
    computePlatformId: int | str | None = None
    chipCode: str = ""
    fileName: str = ""
    filePath: str = ""
    imageWidth: int | None = Field(default=None, ge=1)
    imageHeight: int | None = Field(default=None, ge=1)
    yoloVersion: str | None = Field(default=None, pattern=r"^YOLOv\d+[nsmlx]$")
    fileSize: int | None = Field(default=None, ge=1, le=9223372036854775807)
    fileSha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    tags: list[str] | None = None


class ExternalPlatformConfigPayload(BaseModel):
    mode: Literal["local", "external"] = "local"
    provider: Literal["changlian"] = "changlian"
    base_url: str = ""
    auto_sync_enabled: bool = True
    auto_sync_interval_seconds: int = Field(default=DEFAULT_AUTO_SYNC_INTERVAL_SECONDS, ge=60, le=86400)
    auto_publish_enabled: bool = True
    access_key: Optional[str] = None
    access_secret: Optional[str] = None
    endpoints: EndpointPayload = Field(default_factory=EndpointPayload)


class ExternalPlatformModePayload(BaseModel):
    """The master switch is independent of saved provider credentials."""

    mode: Literal["local", "external"]


class ExternalPlatformRepository:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "external_algorithm_platform"
        self.root.mkdir(parents=True, exist_ok=True)
        self.config_path = self.root / "config.json"
        self.cache_path = self.root / "master-data-cache.json"
        self.history_path = self.root / "sync-history.json"
        self.operations_path = self.root / "sync-operations.json"
        self.lock = FileLock(str(self.root / ".lock"), timeout=30)

    def config(self) -> Dict[str, Any]:
        with self.lock:
            return self._config_unlocked()

    def _config_unlocked(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            return json.loads(json.dumps(DEFAULT_CONFIG))
        try:
            body = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise PlatformError(
                "EXTERNAL_PLATFORM_CONFIG_INVALID", "外部平台配置无法读取", str(error),
                "请恢复 external_algorithm_platform/config.json，或重新保存平台对接配置。", 500,
            ) from error
        if not isinstance(body, dict):
            raise PlatformError(
                "EXTERNAL_PLATFORM_CONFIG_INVALID", "外部平台配置格式不正确", "配置根节点必须为对象。",
                "请重新保存平台对接配置。", 500,
            )
        result = json.loads(json.dumps(DEFAULT_CONFIG))
        result.update(body)
        result["endpoints"] = asdict(ChangLianEndpoints.from_mapping(body.get("endpoints")))
        if str(result.get("mode") or "local") == "external" and not body.get("mode_confirmed_at"):
            # A pre-switch external config may have been copied to a new LAN
            # deployment. Require an explicit 531+ opt-in before any outbound I/O.
            result["mode"] = "local"
            result["auto_sync_enabled"] = False
            result["auto_publish_enabled"] = False
        if str(result.get("mode") or "local") == "external":
            result["auto_sync_enabled"] = True
            result["auto_publish_enabled"] = True
        return result

    def save_config(self, value: Mapping[str, Any], *, preserve_mode: bool = False) -> Dict[str, Any]:
        # Saved connection drafts must not resurrect external mode after the
        # operator turned the master switch off in another tab/process.
        with self.lock:
            current = self._config_unlocked()
            result = dict(current)
            mode = str((current.get("mode") if preserve_mode else value.get("mode")) or "local")
            result.update({
                "schema_version": CONFIG_SCHEMA_VERSION,
                "mode": mode,
                "mode_confirmed_at": utc_now(),
                "provider": str(value.get("provider") or "changlian"),
                "base_url": normalize_base_url(value.get("base_url")),
                "auto_sync_enabled": mode == "external",
                # Legacy compatibility field only; scheduling no longer reads it.
                "auto_sync_interval_seconds": int(value.get("auto_sync_interval_seconds") or DEFAULT_AUTO_SYNC_INTERVAL_SECONDS),
                "auto_publish_enabled": mode == "external",
                "credential_ref": current.get("credential_ref") or DEFAULT_CONFIG["credential_ref"],
                "endpoints": asdict(ChangLianEndpoints.from_mapping(value.get("endpoints"))),
                "updated_at": utc_now(),
            })
            atomic_write_json(self.config_path, result)
        return result

    def set_mode(self, mode: Literal["local", "external"]) -> Dict[str, Any]:
        """Update only the integration switch; retain all saved connection settings."""
        if mode not in {"local", "external"}:
            raise ValueError("Invalid external platform mode")
        with self.lock:
            current = self._config_unlocked()
            current.update({
                "mode": mode,
                "mode_confirmed_at": utc_now(),
                "auto_sync_enabled": mode == "external",
                "auto_publish_enabled": mode == "external",
                "updated_at": utc_now(),
            })
            atomic_write_json(self.config_path, current)
            return current

    def cache(self) -> Dict[str, Any]:
        with self.lock:
            if not self.cache_path.exists():
                return {"schema_version": CACHE_SCHEMA_VERSION, "provider": None}
            try:
                value = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return {"schema_version": CACHE_SCHEMA_VERSION, "provider": None}
            return value if isinstance(value, dict) else {"schema_version": CACHE_SCHEMA_VERSION, "provider": None}

    def save_cache(self, value: Mapping[str, Any]) -> None:
        body = dict(value)
        body["schema_version"] = CACHE_SCHEMA_VERSION
        with self.lock:
            atomic_write_json(self.cache_path, body)

    def history(self) -> list[Dict[str, Any]]:
        with self.lock:
            if not self.history_path.exists():
                return []
            try:
                value = json.loads(self.history_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return []
            return list(value) if isinstance(value, list) else []

    def append_history(self, item: Mapping[str, Any]) -> None:
        with self.lock:
            rows: list[Dict[str, Any]] = []
            if self.history_path.exists():
                try:
                    raw = json.loads(self.history_path.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        rows = list(raw)
                except (OSError, json.JSONDecodeError):
                    rows = []
            rows.insert(0, dict(item))
            atomic_write_json(self.history_path, rows[:MAX_SYNC_HISTORY])

    def _read_sync_operations_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not self.operations_path.exists():
            return {}
        try:
            value = json.loads(self.operations_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(value, dict):
            return {}
        return {
            str(key): dict(item)
            for key, item in value.items()
            if isinstance(item, dict)
        }

    def sync_operation(self, project_id: str) -> Dict[str, Any] | None:
        with self.lock:
            item = self._read_sync_operations_unlocked().get(str(project_id))
            return dict(item) if isinstance(item, dict) else None

    def claim_sync_operation(
        self,
        project_id: str,
        operation: Mapping[str, Any],
    ) -> tuple[bool, Dict[str, Any]]:
        """Atomically reserve the one current sync operation for a project."""
        project_key = str(project_id)
        with self.lock:
            rows = self._read_sync_operations_unlocked()
            current = rows.get(project_key)
            if (
                isinstance(current, dict)
                and str(current.get("status") or "") in SYNC_OPERATION_ACTIVE_STATUSES
            ):
                return False, dict(current)
            value = dict(operation)
            value["schema_version"] = SYNC_OPERATION_SCHEMA_VERSION
            rows[project_key] = value
            atomic_write_json(self.operations_path, rows)
            return True, dict(value)

    def update_sync_operation(
        self,
        project_id: str,
        operation_id: str,
        patch: Mapping[str, Any],
    ) -> Dict[str, Any] | None:
        """CAS-update the current operation so an old worker cannot overwrite a newer one."""
        project_key = str(project_id)
        expected = str(operation_id)
        with self.lock:
            rows = self._read_sync_operations_unlocked()
            current = rows.get(project_key)
            if not isinstance(current, dict) or str(current.get("operation_id") or current.get("id") or "") != expected:
                return dict(current) if isinstance(current, dict) else None
            current = dict(current)
            current.update(dict(patch))
            current["schema_version"] = SYNC_OPERATION_SCHEMA_VERSION
            current["updated_at"] = utc_now()
            rows[project_key] = current
            atomic_write_json(self.operations_path, rows)
            return dict(current)


def normalize_base_url(value: Any) -> str:
    text = str(value or "").strip().rstrip("/")
    if not text:
        return ""
    if not (text.startswith("http://") or text.startswith("https://")):
        raise PlatformError(
            "EXTERNAL_PLATFORM_URL_INVALID",
            "外部平台地址格式不正确",
            "服务地址必须以 http:// 或 https:// 开头。",
            "请填写新畅联 API 的完整服务地址。",
            422,
        )
    return text


def _value_from(body: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in body and body[key] not in (None, ""):
            return body[key]
    return None


# Primary documented ChangLian success contract is code=0.  The official
# compilation only declares an int32 and does not enumerate every success
# value, so 200/SUCCESS remain explicit legacy compatibility until production
# verification or a corrected official contract closes that OPEN question.
SUCCESS_BUSINESS_CODES = {"0", "200", "SUCCESS", "success"}


def _business_code(body: Any) -> str:
    if not isinstance(body, dict) or "code" not in body or body.get("code") is None:
        return ""
    return str(body.get("code"))


def _business_failed(body: Any) -> bool:
    if not isinstance(body, dict):
        return False
    if body.get("success") is False:
        return True
    return body.get("code") is not None and _business_code(body) not in SUCCESS_BUSINESS_CODES


def _business_message(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    return str(body.get("message") or body.get("msg") or body.get("reason") or body.get("detail") or "")


class ChangLianBusinessError(RuntimeError):
    def __init__(self, *, code: str, message: str, endpoint: str = "", http_status: int | None = None):
        self.business_code = str(code or "")
        self.endpoint = str(endpoint or "")
        self.http_status = http_status
        self.remote_message = str(message or "新畅联返回失败")
        code_text = self.business_code or "-"
        self.detail = f"新畅联业务码 {code_text}：{self.remote_message}"
        super().__init__(self.detail)


def _unwrap(body: Any) -> Any:
    if not isinstance(body, dict):
        return body
    if _business_failed(body):
        raise ChangLianBusinessError(code=_business_code(body), message=_business_message(body) or "新畅联返回失败")
    for key in ("data", "result"):
        if key in body:
            return body[key]
    return body


def extract_items(value: Any) -> list[Dict[str, Any]]:
    value = _unwrap(value)
    if isinstance(value, list):
        return [dict(row) for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return []
    for key in ("items", "rows", "records", "list", "content", "data"):
        rows = value.get(key)
        if isinstance(rows, list):
            return [dict(row) for row in rows if isinstance(row, dict)]
        if isinstance(rows, dict):
            nested = extract_items(rows)
            if nested:
                return nested
    if any(key in value for key in ("categoryId", "productId", "computePlatformId", "analysisId")):
        return [dict(value)]
    return []


def validated_product_snapshot(value: Any, *, numeric_ids: bool = False) -> list[Dict[str, Any]]:
    """Validate the documented product list envelope without inferring deletion.

    listAll has no documented completeness/deletion guarantee. Even a valid
    empty observation must never authorize a destructive reconciliation.
    """
    def invalid(reason: str):
        raise PlatformError("EXTERNAL_PRODUCT_RESPONSE_INVALID", "新畅联产品响应不完整或格式异常",
                            reason, "保留上次有效数据；请核对官方接口响应后重试。", 502)
    if not isinstance(value, dict) or not isinstance(value.get("data"), list):
        invalid("产品列表必须返回包含 data 数组的对象")
    if numeric_ids and "code" not in value:
        invalid("实际产品接口缺少明确的业务成功状态")
    if "code" in value and (isinstance(value["code"], bool) or str(value["code"]) not in {"0", "200"}):
        invalid("产品列表业务状态不是成功")
    rows = value["data"]
    if "total" in value:
        total = value["total"]
        if isinstance(total, bool) or not isinstance(total, int) or total < 0 or total != len(rows):
            invalid("listAll 返回总量与记录数量不一致")
    identities = set()
    result = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            invalid(f"第 {index} 条产品记录不是对象")
        identity = row.get("productId")
        if isinstance(identity, bool) or not isinstance(identity, (str, int)) or not str(identity).strip():
            invalid(f"第 {index} 条产品缺少合法 productId")
        identity = str(identity).strip()
        if numeric_ids and (not identity.isascii() or not identity.isdigit() or not 0 < int(identity) <= 9223372036854775807 or identity != str(int(identity))):
            invalid(f"第 {index} 条产品 productId 不是正 int64")
        if identity in identities:
            invalid(f"第 {index} 条产品 ID 重复")
        if not isinstance(row.get("productName"), str) or not row["productName"].strip():
            invalid(f"第 {index} 条产品缺少名称")
        if isinstance(row.get("productType"), bool) or str(row.get("productType")) != "3":
            invalid(f"第 {index} 条产品 productType 缺失或不是算法产品")
        if isinstance(row.get("status"), bool) or str(row.get("status")) not in {"1", "2"}:
            invalid(f"第 {index} 条产品 status 缺失或未知")
        identities.add(identity)
        result.append(dict(row))
    return result


def flatten_category_tree(value: Any) -> list[Dict[str, Any]]:
    roots = extract_items(value)
    result: list[Dict[str, Any]] = []

    def walk(row: Mapping[str, Any], parent_id: Any = None) -> None:
        item = dict(row)
        item.setdefault("parentId", parent_id)
        children = item.pop("children", None)
        result.append(item)
        if isinstance(children, list):
            current_id = _value_from(item, "categoryId", "id")
            for child in children:
                if isinstance(child, dict):
                    walk(child, current_id)

    for root in roots:
        walk(root)
    return result


class _ResponseAdapter:
    @staticmethod
    def json(response: requests.Response) -> Any:
        try:
            return response.json()
        except ValueError as error:
            raise RuntimeError(f"外部平台返回的不是 JSON（HTTP {response.status_code}）") from error



def _compact_params(values: Mapping[str, Any]) -> Dict[str, Any]:
    return {str(key): value for key, value in values.items() if value not in (None, "")}


def _remote_json_id(value: Any) -> Any:
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    return value


def _remote_path_ids(values: Iterable[Any]) -> str:
    result = [str(value).strip() for value in values if str(value or "").strip()]
    if not result:
        raise ValueError("至少需要一个远端 ID")
    return ",".join(result)


def _dump_version_payload(payload: Mapping[str, Any]) -> Dict[str, Any]:
    body = {key: value for key, value in dict(payload).items() if value not in (None, "")}
    for key in ("algoVersionId", "analysisId", "productId"):
        if key in body:
            body[key] = _remote_json_id(body[key])
    return body


def _dump_weight_payload(payload: Mapping[str, Any]) -> Dict[str, Any]:
    body = {key: value for key, value in dict(payload).items() if value not in (None, "")}
    for key in ("weightId", "algoVersionId", "computePlatformId"):
        if key in body:
            body[key] = _remote_json_id(body[key])
    return body

class _SharedChangLianBearer:
    """Process-local, service-scoped singleflight token for saved credentials.

    Never share requests.Session objects, expose a token in persisted state, or
    reuse a token under a changed URL/credential/endpoint fingerprint.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._scope = ""
        self._token_type = "Bearer"
        self._token = ""
        self._expires_at = 0.0

    def acquire(self, scope: str, refresh: Callable[[], tuple[str, str, float]]) -> tuple[str, str]:
        with self._lock:
            if self._scope == scope and self._token and time.monotonic() < self._expires_at:
                return self._token_type, self._token
            token_type, token, expires_at = refresh()
            self._scope = scope
            self._token_type = token_type
            self._token = token
            self._expires_at = expires_at
            return token_type, token

    def invalidate(self, scope: str | None = None, *, rejected_token: str | None = None) -> None:
        with self._lock:
            if (scope is None or scope == self._scope) and (rejected_token is None or rejected_token == self._token):
                self._scope = ""
                self._token = ""
                self._expires_at = 0.0


class ChangLianClient:
    def __init__(
        self,
        *,
        base_url: str,
        access_key: str,
        access_secret: str,
        endpoints: ChangLianEndpoints,
        session: Optional[requests.Session] = None,
        timeout: float = 15.0,
        audit_callback: Optional[Callable[[Mapping[str, Any]], Any]] = None,
    ):
        self.base_url = normalize_base_url(base_url)
        self.access_key = str(access_key or "").strip()
        self.access_secret = str(access_secret or "")
        self.endpoints = endpoints
        self.session = session or requests.Session()
        self.timeout = timeout
        self._token = ""
        self._token_type = "Bearer"
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()
        self._shared_bearer_cache: _SharedChangLianBearer | None = None
        # Provider clients created by an integration service re-check the
        # persisted master switch before EVERY HTTP call, including auth calls.
        # This also fences clients created before the operator switched off.
        self._external_enabled_check: Callable[[], None] | None = None
        self.audit_callback = audit_callback
        self.audit_context: Dict[str, Any] = {}
        if not self.access_key or not self.access_secret:
            raise PlatformError(
                "EXTERNAL_PLATFORM_CREDENTIAL_REQUIRED",
                "新畅联应用凭据尚未配置",
                "AccessKey / AccessSecret 缺失。",
                "请先在“配置中心 → 平台对接”保存应用凭据。",
                422,
            )

    def _url(self, path: str) -> str:
        return urljoin(self.base_url + "/", str(path or "").lstrip("/"))

    def _auth_scope(self) -> str:
        return hashlib.sha256(json.dumps([
            self.base_url, self.access_key, self.access_secret,
            self.endpoints.test_sign, self.endpoints.token,
        ], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

    def set_audit_context(self, **context: Any) -> None:
        self.audit_context.update({key: value for key, value in context.items() if value not in (None, "")})

    def _operation_for_path(self, path: str) -> str:
        current = str(path or "").split("?", 1)[0]
        if current == self.endpoints.test_sign:
            return "auth_signature"
        if current == self.endpoints.token:
            return "auth_token"
        if current == self.endpoints.logout:
            return "auth_logout"
        if "/internal/base/category/" in current:
            return "category_list"
        if "/internal/base/compute-platform/" in current:
            return "compute_platform_list"
        if "/internal/algorithm/product-ai/" in current:
            return "product_detail" if "/getInfo/" in current else "product_list"
        if "/internal/algorithm/algorithm-analysis/" in current:
            return "analysis_detail" if "/getInfo/" in current else "analysis_list"
        if "/internal/algorithm/algorithm-version/" in current:
            if current.endswith("/add"):
                return "version_create"
            if current.endswith("/edit"):
                return "version_edit"
            if "/remove/" in current:
                return "version_remove"
            if "/getInfo/" in current:
                return "version_detail"
            return "version_list"
        if "/internal/algorithm/algorithm-weight/" in current:
            if current.endswith("/add"):
                return "weight_create"
            if current.endswith("/edit"):
                return "weight_edit"
            if "/remove/" in current:
                return "weight_remove"
            if "/getInfo/" in current:
                return "weight_detail"
            return "weight_list"
        return "http_request"

    def _emit_audit(self, event: Mapping[str, Any]) -> None:
        if not self.audit_callback:
            return
        try:
            self.audit_callback(redact({"provider": "changlian", **self.audit_context, **dict(event)}))
        except Exception:
            # Audit persistence must never change remote-call semantics.
            pass

    def _request(
        self,
        method: str,
        path: str,
        *,
        auth: bool = False,
        **kwargs: Any,
    ) -> Any:
        if self._external_enabled_check is not None:
            self._external_enabled_check()
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("Accept", "application/json")
        if auth:
            with measure('external.auth_wait'):
                token_type, token = self.token()
            # The official OpenAPI compilation declares Authorization: Bearer
            # for all internal business APIs. "Access-Token" in logout prose
            # names the token value; it is not the HTTP header name.
            headers.pop("Access-Token", None)
            headers["Authorization"] = f"{token_type} {token}".strip()
        started = time.perf_counter()
        correlation_id = hashlib.sha256(f"{time.time_ns()}:{method}:{path}".encode()).hexdigest()[:24]
        request_snapshot = {
            "headers": headers,
            "params": kwargs.get("params") or {},
            "json": kwargs.get("json") or {},
        }
        try:
            kind = ('external.http.auth' if path in {self.endpoints.test_sign, self.endpoints.token}
                    else 'external.http.business')
            with measure(kind):
                if self._external_enabled_check is not None:
                    self._external_enabled_check()
                response = self.session.request(
                    method.upper(),
                    self._url(path),
                    headers=headers,
                    timeout=self.timeout,
                    **kwargs,
                )
        except requests.RequestException as error:
            self._emit_audit({
                "operation": self._operation_for_path(path), "status": "UNKNOWN", "method": method,
                "endpoint": str(path), "duration_ms": int((time.perf_counter() - started) * 1000),
                "correlation_id": correlation_id, "request": request_snapshot,
                "error_code": type(error).__name__, "error_message": str(error),
            })
            raise RuntimeError(f"无法连接外部平台：{type(error).__name__}") from error
        try:
            body = response.json()
        except ValueError:
            body = {"raw": str(getattr(response, "text", ""))[:2000]}
        response_headers = getattr(response, "headers", {}) or {}
        request_id = str(
            response_headers.get("X-Request-Id") or response_headers.get("X-Request-ID")
            or response_headers.get("X-Correlation-Id") or response_headers.get("Trace-Id") or ""
        )
        business_code = _business_code(body)
        business_failed = _business_failed(body)
        http_ok = 200 <= response.status_code < 300
        message = _business_message(body)
        self._emit_audit({
            "operation": self._operation_for_path(path),
            "status": "SUCCESS" if http_ok and not business_failed else "FAILED",
            "method": method, "endpoint": str(path), "http_status": response.status_code,
            "business_code": business_code, "duration_ms": int((time.perf_counter() - started) * 1000),
            "request_id": request_id, "correlation_id": correlation_id,
            "request": request_snapshot, "response": body,
            "error_code": business_code if (business_failed or not http_ok) else "",
            "error_message": message if (business_failed or not http_ok) else "",
        })
        if auth and response.status_code == 401:
            # Do not replay a potentially mutating request. A later explicit
            # request may authenticate afresh after the server revoked a token.
            if self._shared_bearer_cache is not None:
                self._shared_bearer_cache.invalidate(self._auth_scope(), rejected_token=token)
            self._token = ""
            self._token_expires_at = 0.0
        if not http_ok:
            suffix = f"：{message}" if message else ""
            raise RuntimeError(f"外部平台请求失败 HTTP {response.status_code}{suffix}")
        if business_failed:
            raise ChangLianBusinessError(code=business_code, message=message or "新畅联返回失败", endpoint=str(path), http_status=response.status_code)
        return body

    def _signature(self) -> Dict[str, str]:
        params = {"access_key": self.access_key, "access_secret": self.access_secret}
        body = _unwrap(self._request("POST", self.endpoints.test_sign, params=params))
        if not isinstance(body, dict):
            raise RuntimeError("签名测试接口未返回 timestamp / nonce / signature")
        timestamp = _value_from(body, "timestamp", "timeStamp")
        nonce = _value_from(body, "nonce", "nonceStr")
        signature = _value_from(body, "signature", "sign")
        if not timestamp or not nonce or not signature:
            raise RuntimeError("签名测试接口缺少 timestamp / nonce / signature")
        return {
            "Timestamp": str(timestamp),
            "Nonce": str(nonce),
            "Signature": str(signature),
        }

    def _fetch_new_token(self) -> tuple[str, str, float]:
        signature_headers = self._signature()
        headers = {"Access-Key": self.access_key, **signature_headers}
        body = _unwrap(self._request("POST", self.endpoints.token, headers=headers))
        if not isinstance(body, dict):
            raise RuntimeError("Token 接口返回格式不正确")
        token = _value_from(body, "accessToken", "access_token", "token")
        if not token:
            raise RuntimeError("Token 接口未返回 accessToken")
        token_type = str(_value_from(body, "tokenType", "token_type") or "Bearer")
        try:
            expires_in = max(30, int(_value_from(body, "expiresIn", "expires_in") or 3600))
        except (TypeError, ValueError):
            expires_in = 3600
        return token_type, str(token), time.monotonic() + max(15, int(expires_in * 0.8))

    def token(self) -> tuple[str, str]:
        if self._shared_bearer_cache is not None:
            return self._shared_bearer_cache.acquire(self._auth_scope(), self._fetch_new_token)
        now = time.monotonic()
        if self._token and now < self._token_expires_at:
            return self._token_type, self._token
        with self._token_lock:
            now = time.monotonic()
            if self._token and now < self._token_expires_at:
                return self._token_type, self._token
            token_type, token, expires_at = self._fetch_new_token()
            self._token = token
            self._token_type = token_type
            self._token_expires_at = expires_at
            return token_type, self._token

    def probe(self) -> Dict[str, Any]:
        token_type, _ = self.token()
        return {
            "ok": True,
            "provider": "changlian",
            "provider_name": "新畅联",
            "auth": "ok",
            "token_type": token_type,
        }

    def logout(self) -> Any:
        try:
            return self._request("POST", self.endpoints.logout, auth=True)
        finally:
            if self._shared_bearer_cache is not None:
                self._shared_bearer_cache.invalidate(self._auth_scope())
            self._token = ""
            self._token_expires_at = 0.0

    def category_tree(self) -> Any:
        return self._request("GET", self.endpoints.category_tree, auth=True)

    def category_page(
        self,
        *,
        page_num: int,
        page_size: int,
        parent_id: Any = None,
        category_type: Any = None,
        category_code: Any = None,
        category_name: Any = None,
    ) -> Any:
        return self._request(
            "GET",
            self.endpoints.category_list,
            auth=True,
            params=_compact_params({
                "pageNum": page_num,
                "pageSize": page_size,
                "parentId": parent_id,
                "categoryType": category_type,
                "categoryCode": category_code,
                "categoryName": category_name,
            }),
        )

    def category_list_all(
        self,
        *,
        category_type: Any = None,
        category_code: Any = None,
        category_name: Any = None,
        parent_id: Any = None,
    ) -> Any:
        return self._request(
            "GET",
            self.endpoints.category_list_all,
            auth=True,
            params=_compact_params({
                "categoryType": category_type,
                "categoryCode": category_code,
                "categoryName": category_name,
                "parentId": parent_id,
            }),
        )

    def product_page(self, *, page_num: int, page_size: int, **filters: Any) -> Any:
        params = {"pageNum": page_num, "pageSize": page_size, **filters}
        params.setdefault("productType", "3")
        params.setdefault("status", "1")
        return self._request("GET", self.endpoints.product_list_page, auth=True, params=_compact_params(params))

    def products(self, **filters: Any) -> Any:
        params = dict(filters)
        params.setdefault("productType", "3")
        params.setdefault("status", "1")
        response = self._request("GET", self.endpoints.product_list, auth=True, params=_compact_params(params))
        # Validate real provider IDs at the boundary; internal legacy snapshots
        # retain their historical stable string identities.
        validated_product_snapshot(response, numeric_ids=True)
        return response

    def product_info(self, product_id: Any) -> Any:
        path = self.endpoints.product_detail.replace("{productId}", str(product_id))
        return self._request("GET", path, auth=True)

    def analysis_page(self, *, page_num: int, page_size: int, **filters: Any) -> Any:
        params = {"pageNum": page_num, "pageSize": page_size, **filters}
        return self._request("GET", self.endpoints.analysis_list_page, auth=True, params=_compact_params(params))

    def analyses(self, product_id: Any) -> Any:
        path = self.endpoints.analysis_by_product.replace("{productId}", str(product_id))
        return self._request("GET", path, auth=True)

    def analysis_list_all(self, **filters: Any) -> Any:
        return self._request("GET", self.endpoints.analysis_list_all, auth=True, params=_compact_params(filters))

    def analysis_info(self, analysis_id: Any) -> Any:
        path = self.endpoints.analysis_detail.replace("{analysisId}", str(analysis_id))
        return self._request("GET", path, auth=True)

    def compute_platform_page(self, *, page_num: int, page_size: int, **filters: Any) -> Any:
        params = {"pageNum": page_num, "pageSize": page_size, **filters}
        return self._request("GET", self.endpoints.compute_platform_list_page, auth=True, params=_compact_params(params))

    def compute_platforms(self, **filters: Any) -> Any:
        # listAll must carry every child; a root-only cache cannot safely bind chips.
        return self._request("GET", self.endpoints.compute_platform_list, auth=True,
                             params=_compact_params({"showChildren": "true", **filters}))

    def version_create(self, payload: Mapping[str, Any]) -> Any:
        body = _dump_version_payload(payload)
        has_analysis = body.get("analysisId") not in (None, "")
        has_product = body.get("productId") not in (None, "")
        if has_analysis == has_product:
            raise ValueError("新增算法版本时 analysisId 与 productId 必须二选一")
        # Official API only requires the new Version to bind exactly one of
        # analysisId/productId. versionName/versionNo are optional wire fields;
        # higher-level publishing code may impose a stable local identity.
        return self._request("POST", self.endpoints.version_create, auth=True, json=body)

    def version_edit(self, payload: Mapping[str, Any]) -> Any:
        body = _dump_version_payload(payload)
        if body.get("algoVersionId") in (None, ""):
            raise ValueError("修改算法版本必须提供 algoVersionId")
        return self._request("POST", self.endpoints.version_edit, auth=True, json=body)

    def version_remove(self, algo_version_ids: Iterable[Any]) -> Any:
        path = self.endpoints.version_remove.replace("{algoVersionIds}", _remote_path_ids(algo_version_ids))
        return self._request("GET", path, auth=True)

    def version_page(self, *, page_num: int, page_size: int, **filters: Any) -> Any:
        params = {"pageNum": page_num, "pageSize": page_size, **filters}
        return self._request("GET", self.endpoints.version_list_page, auth=True, params=_compact_params(params))

    def version_list_by_product(self, product_id: Any) -> Any:
        path = self.endpoints.version_list_by_product.replace("{productId}", str(product_id))
        return self._request("GET", path, auth=True)

    def version_list_by_analysis(self, analysis_id: Any) -> Any:
        path = self.endpoints.version_list_by_analysis.replace("{analysisId}", str(analysis_id))
        return self._request("GET", path, auth=True)

    def version_list_all(self, **filters: Any) -> Any:
        return self._request("GET", self.endpoints.version_list_all, auth=True, params=_compact_params(filters))

    def version_info(self, algo_version_id: Any) -> Any:
        path = self.endpoints.version_detail.replace("{algoVersionId}", str(algo_version_id))
        return self._request("GET", path, auth=True)

    def weight_create(self, payload: Mapping[str, Any]) -> Any:
        body = _dump_weight_payload(payload)
        if body.get("algoVersionId") in (None, ""):
            raise ValueError("新增算法权重文件必须提供 algoVersionId")
        # Official API marks only algoVersionId as required for add. Provider
        # fields such as chipCode are optional at the HTTP contract layer.
        # The publish service separately enforces our delivery requirements for
        # computePlatformId/fileName/filePath and chip-specific RKNN artifacts.
        return self._request("POST", self.endpoints.weight_create, auth=True, json=body)

    def weight_edit(self, payload: Mapping[str, Any]) -> Any:
        body = _dump_weight_payload(payload)
        if body.get("weightId") in (None, ""):
            raise ValueError("修改算法权重文件必须提供 weightId")
        return self._request("POST", self.endpoints.weight_edit, auth=True, json=body)

    def weight_remove(self, weight_ids: Iterable[Any]) -> Any:
        path = self.endpoints.weight_remove.replace("{weightIds}", _remote_path_ids(weight_ids))
        return self._request("GET", path, auth=True)

    def weight_page(self, *, page_num: int, page_size: int, **filters: Any) -> Any:
        params = {"pageNum": page_num, "pageSize": page_size, **filters}
        return self._request("GET", self.endpoints.weight_list_page, auth=True, params=_compact_params(params))

    def weight_list_by_version(self, algo_version_id: Any) -> Any:
        path = self.endpoints.weight_list_by_version.replace("{algoVersionId}", str(algo_version_id))
        return self._request("GET", path, auth=True)

    def weight_list_by_product(
        self,
        product_id: Any,
        *,
        algo_version_id: Any = None,
        compute_platform_id: Any = None,
        compute_platform_code: Any = None,
    ) -> Any:
        path = self.endpoints.weight_list_by_product.replace("{productId}", str(product_id))
        return self._request(
            "GET",
            path,
            auth=True,
            params=_compact_params({
                "algoVersionId": algo_version_id,
                "computePlatformId": compute_platform_id,
                "computePlatformCode": compute_platform_code,
            }),
        )

    def weight_info(self, weight_id: Any, *, with_tags: Optional[bool] = None) -> Any:
        identity = str(weight_id)
        path = self.endpoints.weight_detail.replace("{weightId}", identity)
        # Opt-in candidate contract. Existing publication readback remains unchanged.
        query = {} if with_tags is None else {"params": {"withTags": str(with_tags).lower()}}
        return self._request("GET", path, auth=True, **query)


def _category_id(row: Mapping[str, Any]) -> str:
    direct = _value_from(row, "categoryId", "category_id")
    if direct:
        return str(direct)
    category = row.get("category")
    if isinstance(category, dict):
        value = _value_from(category, "categoryId", "id")
        return str(value or "")
    return ""


def _product_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "productId", "product_id", "id") or "").strip()


def _analysis_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "analysisId", "analysis_id", "id") or "").strip()


def _analysis_product_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "productId", "product_id") or "").strip()


def _group_analysis_summaries_by_product(
    rows: Iterable[Mapping[str, Any]],
    product_ids: Iterable[str],
) -> Dict[str, list[Dict[str, Any]]] | None:
    """Group listAll summaries when ownership is explicit and unambiguous.

    listAll is a performance index only. If any row omits productId we return
    None so callers can fall back to listByProduct without weakening truth.
    Rows for products outside the visual-product set are ignored.
    """
    known = {str(value) for value in product_ids if str(value)}
    grouped: Dict[str, list[Dict[str, Any]]] = {pid: [] for pid in known}
    owner_by_analysis: Dict[str, str] = {}
    seen_by_product: Dict[str, set[str]] = {pid: set() for pid in known}

    for raw in rows:
        row = dict(raw)
        product_id = _analysis_product_id(row)
        if not product_id:
            return None
        if product_id not in known:
            continue
        analysis_id = _analysis_id(row)
        previous_owner = owner_by_analysis.get(analysis_id)
        if previous_owner and previous_owner != product_id:
            raise PlatformError(
                "EXTERNAL_ANALYSIS_PRODUCT_AMBIGUOUS",
                "新畅联分析方式所属产品冲突",
                f"analysisId={analysis_id}; products={previous_owner},{product_id}",
                "请核对分析方式 listAll 返回的 productId；平台不会把同一分析方式归入多个算法产品。",
                502,
            )
        owner_by_analysis[analysis_id] = product_id
        if analysis_id in seen_by_product[product_id]:
            continue
        seen_by_product[product_id].add(analysis_id)
        grouped[product_id].append(row)
    return grouped


def _compute_platform_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "computePlatformId", "compute_platform_id", "id") or "").strip()


def _algo_version_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "algoVersionId", "algorithmVersionId", "versionId", "id") or "").strip()


def _weight_id(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "weightId", "algorithmWeightId", "id") or "").strip()


def _validated_external_items(
    value: Any,
    *,
    id_resolver: Callable[[Mapping[str, Any]], str],
    error_code: str,
    entity_name: str,
) -> list[Dict[str, Any]]:
    rows = extract_items(value)
    missing = [index for index, row in enumerate(rows, start=1) if not id_resolver(row)]
    if missing:
        preview = "、".join(str(index) for index in missing[:10])
        suffix = "…" if len(missing) > 10 else ""
        raise PlatformError(
            error_code,
            f"{entity_name}缺少业务 ID",
            f"新畅联返回的{entity_name}记录中，第 {preview}{suffix} 条无法解析正式业务 ID。",
            "请核对新畅联接口字段契约；平台不会静默跳过缺少业务 ID 的主数据。",
            502,
        )
    return rows


def _migration_complete_rows(value: Any, identity, entity: str) -> list[Dict[str, Any]]:
    """A missing or truncated list is not an empty remote catalog."""
    envelopes = []
    current = value
    while isinstance(current, Mapping):
        envelopes.append(current)
        current = next((current[key] for key in ('data','items','rows','records','list','results')
                        if isinstance(current.get(key),(list,Mapping))), None)
    if not isinstance(current, list) or any(not isinstance(row, Mapping) for row in current):
        raise PlatformError('MIGRATION_REMOTE_RESPONSE_UNKNOWN', f'{entity}无法核验', '', '请核对连接及列表接口。', 502)
    rows = _validated_external_items(current, id_resolver=identity,
                                     error_code='MIGRATION_REMOTE_ID_MISSING', entity_name=entity)
    for envelope in envelopes:
        total = envelope.get('total')
        if (envelope.get('hasNext') or envelope.get('has_next') or envelope.get('next_cursor')
                or (total is not None and (not str(total).isdigit() or int(total) != len(rows)))):
            raise PlatformError('MIGRATION_REMOTE_PAGE_INCOMPLETE', f'{entity}分页不完整', '', '请先取得完整远端清单。', 409)
    if len({identity(row) for row in rows}) != len(rows):
        raise PlatformError('MIGRATION_REMOTE_ID_CONFLICT', f'{entity}包含重复身份', '', '请修复远端身份冲突。', 409)
    return rows


def _validated_compute_platforms(value: Any) -> list[Dict[str, Any]]:
    rows = _validated_external_items(
        value, id_resolver=_compute_platform_id,
        error_code="EXTERNAL_COMPUTE_PLATFORM_ID_MISSING", entity_name="算力环境",
    )
    try:
        compute_platform_catalog(rows)
    except ValueError as error:
        raise PlatformError(
            "EXTERNAL_COMPUTE_PLATFORM_HIERARCHY_INVALID",
            "新畅联算力环境父子关系不完整",
            str(error), "请确认 listAll(showChildren=true) 返回完整且无环的节点。", 502,
        ) from error
    return rows


def _analysis_name(row: Mapping[str, Any]) -> str:
    return str(_value_from(row, "analysisName", "analysisTypeName", "name", "analysisType") or "").strip()


def _analysis_detail_truth(
    client: Any,
    summary: Mapping[str, Any],
    *,
    product_id: str,
) -> Dict[str, Any]:
    analysis_id = _analysis_id(summary)
    rows = _validated_external_items(
        client.analysis_info(analysis_id),
        id_resolver=_analysis_id,
        error_code="EXTERNAL_ANALYSIS_DETAIL_ID_MISSING",
        entity_name=f"分析方式 {analysis_id} 详情",
    )
    matches = [dict(row) for row in rows if _analysis_id(row) == analysis_id]
    if len(matches) != 1:
        raise PlatformError(
            "EXTERNAL_ANALYSIS_DETAIL_ID_MISMATCH",
            "新畅联分析方式详情身份不一致",
            f"analysisId={analysis_id}; matches={len(matches)}",
            "请核对 getInfo/{analysisId} 返回的 analysisId；平台不会使用其他分析方式详情判断训练资格。",
            502,
        )
    detail = matches[0]
    detail_product_id = str(_value_from(detail, "productId", "product_id") or "").strip()
    if detail_product_id and detail_product_id != str(product_id):
        raise PlatformError(
            "EXTERNAL_ANALYSIS_DETAIL_PRODUCT_MISMATCH",
            "新畅联分析方式详情所属产品不一致",
            f"analysisId={analysis_id}; expectedProductId={product_id}; actualProductId={detail_product_id}",
            "请核对分析方式与算法产品关联关系后重新同步。",
            502,
        )
    status = _value_from(detail, "status")
    analysis_type = _value_from(detail, "analysisType", "analysis_type")
    if status is None or analysis_type in (None, ""):
        raise PlatformError(
            "EXTERNAL_ANALYSIS_DETAIL_INCOMPLETE",
            "新畅联分析方式详情缺少训练准入字段",
            f"analysisId={analysis_id}; status={status!r}; analysisType={analysis_type!r}",
            "训练资格必须由 getInfo/{analysisId} 明确返回 status 和 analysisType；平台不会从名称或列表摘要猜测。",
            502,
        )
    # Detail values are authoritative. Keep harmless list-only fields as fallback,
    # but never let listByProduct override status/analysisType from getInfo.
    merged = dict(summary)
    merged.update(detail)
    merged["status"] = status
    merged["analysisType"] = analysis_type
    return merged


def _analysis_summary(row: Mapping[str, Any]) -> Dict[str, Any]:
    status_value = _value_from(row, "status")
    return {
        "analysis_id": _analysis_id(row),
        "analysis_name": _analysis_name(row),
        "analysis_type": str(_value_from(row, "analysisType", "analysis_type") or "").strip(),
        "status": "" if status_value is None else str(status_value).strip(),
        "compute_platform_ids": list(row.get("computePlatformIds") or row.get("compute_platform_ids") or []),
    }


def _analysis_is_enabled(row: Mapping[str, Any]) -> bool:
    # Official ChangLian contract is exact: status=1 means enabled.
    # Missing, unknown, false-like, or any other value must fail closed.
    status_value = _value_from(row, "status")
    return status_value is not None and str(status_value).strip() == "1"


def _analysis_is_visual(row: Mapping[str, Any]) -> bool:
    # Official ChangLian contract is exact: analysisType=1 means visual AI.
    # Never infer training eligibility from names such as "视觉"/"vision".
    return str(_value_from(row, "analysisType", "analysis_type") or "").strip() == "1"


def _visual_analysis_rows(rows: Iterable[Mapping[str, Any]]) -> list[Dict[str, Any]]:
    return [
        dict(row)
        for row in rows
        if _analysis_id(row) and _analysis_is_visual(row) and _analysis_is_enabled(row)
    ]


def _choose_analysis(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    values = [dict(row) for row in rows]
    visual = _visual_analysis_rows(values)
    return visual[0] if visual else {}


def _stable_external_id(provider: str, product_id: str) -> str:
    digest = hashlib.sha256(f"{provider}:{product_id}".encode("utf-8")).hexdigest()[:16]
    return f"ext_{provider.lower()}_{digest}"


def master_data_digest(
    *,
    categories: Iterable[Mapping[str, Any]],
    products: Iterable[Mapping[str, Any]],
    analyses_by_product: Mapping[str, Iterable[Mapping[str, Any]]],
    compute_platforms: Iterable[Mapping[str, Any]],
) -> str:
    def stable_rows(rows: Iterable[Mapping[str, Any]], id_resolver: Callable[[Mapping[str, Any]], str]):
        values = [dict(row) for row in rows]
        return sorted(
            values,
            key=lambda row: (
                str(id_resolver(row) or ""),
                json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            ),
        )

    canonical = {
        "categories": stable_rows(
            categories,
            lambda row: str(_value_from(row, "categoryId", "id") or ""),
        ),
        "products": stable_rows(products, _product_id),
        "analyses_by_product": {
            str(product_id): stable_rows(rows, _analysis_id)
            for product_id, rows in sorted(
                ((str(key), value) for key, value in analyses_by_product.items()),
                key=lambda item: item[0],
            )
        },
        "compute_platforms": stable_rows(compute_platforms, _compute_platform_id),
    }
    encoded = json.dumps(
        canonical,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def mirror_products_to_algorithms(
    *,
    algorithms_path: Path,
    products: Iterable[Mapping[str, Any]],
    categories: Iterable[Mapping[str, Any]],
    analyses_by_product: Mapping[str, Iterable[Mapping[str, Any]]],
    provider: str = PROVIDER_CHANGLIAN,
    synced_at: Optional[str] = None,
    master_digest: str = "",
    connection_fingerprint: str = "",
    observe_absence: bool = True,
) -> Dict[str, int]:
    synced_at = synced_at or utc_now()
    algorithms_path = Path(algorithms_path)
    lock = FileLock(str(algorithms_path.resolve()) + ".lock", timeout=30)
    category_names: Dict[str, str] = {}
    for category in categories:
        cid = str(_value_from(category, "categoryId", "id") or "")
        if cid:
            category_names[cid] = str(_value_from(category, "categoryName", "name") or cid)

    incoming: Dict[str, Dict[str, Any]] = {}
    for raw in products:
        product = dict(raw)
        pid = _product_id(product)
        if not pid:
            continue
        analyses = [dict(item) for item in analyses_by_product.get(pid, [])]
        visual_analyses = _visual_analysis_rows(analyses)
        selected_analysis = _choose_analysis(analyses)
        cid = _category_id(product)
        name = str(_value_from(product, "productName", "name", "algorithmName") or pid).strip()
        product_status = str(_value_from(product, "status") or "1").strip()
        incoming[pid] = {
            "id": _stable_external_id(provider, pid),
            "name": name,
            "remark": str(_value_from(product, "remark", "description", "productDesc") or ""),
            "industry": category_names.get(cid, str(_value_from(product, "categoryName") or "")),
            "algorithm_type": _analysis_name(selected_analysis) or "外部视觉算法",
            "source_type": SOURCE_EXTERNAL,
            "provider_type": provider,
            "source_name": "新畅联" if provider == PROVIDER_CHANGLIAN else provider,
            "master_data_readonly": True,
            "external_product_id": pid,
            "external_product_code": str(_value_from(product, "productCode", "code") or ""),
            "external_analysis_id": _analysis_id(selected_analysis),
            "external_analysis_ids": [_analysis_id(row) for row in visual_analyses],
            "external_analyses": [_analysis_summary(row) for row in analyses if _analysis_id(row)],
            "external_category_id": cid,
            "external_compute_platform_ids": list(
                selected_analysis.get("computePlatformIds")
                or selected_analysis.get("compute_platform_ids")
                or []
            ),
            "external_active": product_status == "1",
            "external_status": product_status,
            "external_delete_pending": False,
            "external_delete_pending_at": "",
            "external_deletion_status": "NORMAL",
            "external_last_synced_at": synced_at,
            "external_master_data_digest": str(master_digest or ""),
            "external_connection_fingerprint": str(connection_fingerprint or ""),
        }

    if connection_fingerprint:
        repository = open_algorithm_repository(algorithms_path)
        conflicts = []
        for pid in incoming:
            existing = repository.read_one(_stable_external_id(provider, pid))
            stored = str((existing or {}).get("external_connection_fingerprint") or "")
            if stored and stored != connection_fingerprint:
                conflicts.append(pid)
        if conflicts:
            # A remote product id is only unique inside one connection/tenant.
            # Never overwrite another tenant's mirrored algorithm silently.
            raise ValueError(
                "EXTERNAL_CONNECTION_IDENTITY_CONFLICT: remote products already "
                "belong to another connection/tenant: "
                + ", ".join(sorted(conflicts)[:10])
            )

    return open_algorithm_repository(algorithms_path).sync_external_algorithms(incoming, provider=provider, synced_at=synced_at,
                                                                           observe_absence=observe_absence)


def _merge_remote_weight_state(
    incoming: Iterable[Mapping[str, Any]],
    existing: Iterable[Mapping[str, Any]],
    *,
    snapshot_complete: bool = True,
) -> list[Dict[str, Any]]:
    """Merge remote observations while preserving every local asset fact.

    ``snapshot_complete`` is the provider-level proof that the weight list for
    this version was read in full. Only then may an absent Weight be treated as a
    removal; a truncated or partially fetched pass keeps the previous visibility
    so an incomplete sync can never be recorded as a remote withdrawal.
    """
    local = {
        str(row.get("weight_id") or ""): dict(row)
        for row in existing if isinstance(row, Mapping)
    }
    merged: list[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw in incoming:
        row = dict(raw)
        weight_id = str(row.get("weight_id") or "")
        previous = local.get(weight_id)
        if previous:
            seen.add(weight_id)
            old_sha = str(previous.get("file_sha256") or "").strip().lower()
            new_sha = str(row.get("file_sha256") or "").strip().lower()
            old_size = str(previous.get("file_size") or "").strip()
            new_size = str(row.get("file_size") or "").strip()
            path_changed = bool(row.get("file_path") and previous.get("file_path")
                                and row["file_path"] != previous["file_path"])
            content_changed = bool(
                (old_sha and old_sha != new_sha and (new_sha or snapshot_complete))
                or (old_size.isdecimal() and new_size.isdecimal() and int(old_size) != int(new_size))
                or (path_changed and not new_sha)
            )
            for key in _PRESERVED_WEIGHT_EVIDENCE:
                if key in previous:
                    row[key] = previous[key]
            for key in (
                "file_name", "file_path", "file_sha256", "file_size",
                "image_width", "image_height", "yolo_version", "chip_code",
                "compute_platform_id", "compute_platform_code", "tags",
            ):
                if row.get(key) in (None, "", [], {}) and previous.get(key) not in (None, "", [], {}):
                    row[key] = previous[key]
            if content_changed:
                row["file_sha256"] = new_sha
                row["file_size"] = int(new_size) if new_size.isdecimal() else None
                row["download_status"] = "REMOTE_CHANGED"
                # New bytes are not covered by the old verification: drop every
                # qualification that was earned against the previous digest.
                for key in _CONTENT_BOUND_QUALIFICATION:
                    row.pop(key, None)
                if row.get("local_sha256"):
                    row["superseded_local_sha256"] = row["local_sha256"]
                    row["superseded_local_path"] = row.get("local_path", "")
                for key in ("local_path", "local_sha256", "local_verified_size", "local_verified_mtime_ns",
                            "artifact_id", "artifact_uploaded", "storage_status", "storage_error",
                            "asset_status", "asset_status_reason", "download_error"):
                    row.pop(key, None)
                row["pretrained_ready"] = False
                row["pretrained_eligible"] = False
                row["artifact_verified"] = False
                row["remote_sha256_verified"] = False
            row["remote_visibility"] = "OBSERVED"
        merged.append(row)
    for weight_id, previous in local.items():
        if weight_id and weight_id not in seen:
            preserved = dict(previous)
            if snapshot_complete:
                preserved["remote_visibility"] = "UNOBSERVED"
                preserved["remote_unobserved_at"] = utc_now()
            else:
                preserved["remote_visibility"] = str(
                    previous.get("remote_visibility") or "OBSERVED"
                )
                preserved["remote_snapshot_incomplete"] = True
            merged.append(preserved)
    return merged


# ---------------------------------------------------------------------------
# External weight role, target and local asset state
# ---------------------------------------------------------------------------
# Role of one remote Weight. The role is decided from the formal file extension
# contract plus the provider's own compute-platform/chip facts, never from "it
# looks like a model".
# The user-approved automatic download scope. Anything else (pth/pdparams/zip/
# tar/gz/paddle, unknown suffixes) keeps its metadata and is never fetched by a
# background pass.
WEIGHT_AUTO_DOWNLOAD_SUFFIXES = frozenset(
    {".pt", ".onnx", ".rknn", ".bmodel", ".om", ".engine"}
)

WEIGHT_STATE_DONE = "DONE"
WEIGHT_STATE_NEEDS_DOWNLOAD = "NEEDS_DOWNLOAD"
WEIGHT_STATE_NEEDS_UPLOAD = "NEEDS_UPLOAD"
WEIGHT_STATE_STORAGE_UNCONFIGURED = "STORAGE_UNCONFIGURED"
WEIGHT_STATE_UNCLASSIFIED = "UNCLASSIFIED"
WEIGHT_STATE_LOCAL_MISSING = "LOCAL_MISSING"

WEIGHT_STATE_NEEDS = (WEIGHT_STATE_NEEDS_DOWNLOAD, WEIGHT_STATE_NEEDS_UPLOAD)

# Local asset evidence that a remote observation must never overwrite: the
# provider owns the metadata, this platform owns what it actually downloaded,
# verified, archived, reused and qualified.
_PRESERVED_WEIGHT_EVIDENCE = (
    "download_status", "download_error", "artifact_verified", "artifact_id",
    "remote_sha256_verified", "remote_sha256_missing",
    "local_path", "local_sha256", "downloaded_at",
    "local_verified_size", "local_verified_mtime_ns",
    "storage_status", "storage_error", "artifact_uploaded",
    "weight_role", "artifact_target", "asset_status", "asset_status_reason",
    "cache_scope", "content_key", "cache_origin",
    "reused_from_algorithm_id", "reused_from_version_id", "reused_artifact_id",
    "superseded_local_sha256", "superseded_local_path", "remote_changed_at",
    "pretrained_inspected_at", "pretrained_remote_verified",
    "pretrained_security_source", "pretrained_security_detail",
    "pretrained_security_status", "pretrained_eligible", "pretrained_ready",
    "pretrained_recheck_for",
)
# Evidence that only holds for the exact bytes it was produced from.
_CONTENT_BOUND_QUALIFICATION = (
    "pretrained_inspected_at", "pretrained_remote_verified",
    "pretrained_security_source", "pretrained_security_detail",
    "pretrained_security_status",
)

# Automatic continuation of one project's weight downloads. The demand record is
# the durable intent; the Worker heartbeat dispatcher consumes it with backoff
# and a bounded number of automatic attempts, after which only an explicit
# operator action may retry.
WEIGHT_DOWNLOAD_MAX_AUTO_ATTEMPTS = 6
WEIGHT_DOWNLOAD_TASK_LIMIT = 20


def external_weight_processing(version: Mapping[str, Any], weight: Mapping[str, Any]) -> tuple[str, str]:
    """Present one scoped Weight using the existing download, archive and security facts."""
    if str(weight.get("remote_visibility") or "").upper() == "UNOBSERVED" or not weight.get("file_path"):
        return "WEIGHT_MISSING", "远端快照缺少该权重或下载地址"
    download = str(weight.get("download_status") or "")
    if download == "REMOTE_CHANGED":
        return "REMOTE_CHANGED", "远端内容已变化，等待重新获取并核验"
    if download == "FAILED":
        return "DOWNLOAD_FAILED", str(weight.get("download_error") or "")
    classification = classify_external_weight(weight)
    if classification["role"] == WEIGHT_ROLE_PT and version.get("pretrained_source_conflict"):
        return "PT_SOURCE_CONFLICT", "存在多个未能区分训练角色的 PT 权重"
    if not classification["registrable"]:
        return "UNCLASSIFIED", str(classification["reason"])
    if download != "DOWNLOADED":
        return "PENDING_DOWNLOAD", ""
    if classification["role"] == WEIGHT_ROLE_PT:
        if version.get("pretrained_ready") is True and version.get("pretrained_source_weight_id") == weight.get("weight_id"):
            return "TRAINABLE", ""
        status = str(weight.get("pretrained_security_status") or "")
        if status and status != "VERIFIED":
            return status, str(weight.get("pretrained_security_detail") or "")
        if status == "VERIFIED" and not weight.get("remote_sha256_verified"):
            return "REMOTE_DIGEST_MISSING", "缺少可核对的远端内容摘要"
        if not status or version.get("qualification_invalidated_reason") in {
            "remote_pt_conflict_resolved", "remote_weight_unobserved",
        }:
            return "PENDING_CHECK", ""
    if str(weight.get("storage_status") or "") == "UPLOADED":
        return "ARCHIVED", ""
    return "ARCHIVE_PENDING", str(weight.get("storage_error") or weight.get("asset_status_reason") or "")


def _weight_remote_observed(version: Mapping[str, Any]) -> bool:
    """Only a trustworthy version snapshot may drive an automatic download.

    ``UNKNOWN`` means the weight rows could not be read for this version on the
    last sync, so nothing may be inferred from it. Legacy versions without the
    field keep working: their rows were attached from an observed snapshot.
    """
    if not version.get("external_weights"):
        return False
    status = str(version.get("external_weights_status") or "").upper()
    return status != "UNKNOWN"



def _version_qualification_invalidation(
    version: Mapping[str, Any], merged_weights: Iterable[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Version-level qualification dies with the bytes it was earned against.

    Weight-level evidence is already invalidated by ``_merge_remote_weight_state``
    (``REMOTE_CHANGED`` / ``UNOBSERVED``). The version-level training and
    conversion qualification is consumed by the admission paths, so it has to be
    invalidated in the same merge, or an old PT keeps admitting new content.
    """
    merged_weights = list(merged_weights)
    pt_ids = _visible_pt_weight_ids(merged_weights)
    if len(pt_ids) > 1:
        return {"pretrained_eligible": False, "pretrained_ready": False,
                "pretrained_source_conflict": pt_ids,
                "pretrained_inspection_error": "存在多个未能区分训练角色的 PT 权重"}
    if version.get("pretrained_source_conflict"):
        return {
            "pretrained_eligible": False, "pretrained_ready": False,
            "pretrained_source_conflict": [],
            "qualification_invalidated_reason": "remote_pt_conflict_resolved",
            "qualification_invalidated_at": utc_now(),
            "pretrained_inspection_error": "PT 权重冲突已解除，需重新确认剩余权重",
        }
    source = str(version.get("pretrained_source_weight_id") or "").strip()
    if not source:
        return {}
    for row in merged_weights:
        if str(row.get("weight_id") or "") != source:
            continue
        status = str(row.get("download_status") or "").upper()
        visibility = str(row.get("remote_visibility") or "").upper()
        if status == "REMOTE_CHANGED":
            return {
                "pretrained_eligible": False,
                "pretrained_ready": False,
                "pretrained_inspection_error": "远端 PT 内容已变化，原安全验证失效，需重新下载并验证",
                "qualification_invalidated_reason": "remote_content_changed",
                "qualification_invalidated_at": utc_now(),
            }
        if visibility == "UNOBSERVED":
            # Absence blocks new use but is not proven physical deletion: the
            # security evidence is kept so a later confirmed snapshot plus a fresh
            # download verification can restore eligibility (never automatically).
            return {
                "pretrained_eligible": False,
                "pretrained_ready": False,
                "pretrained_inspection_error": "远端 PT 未出现在最新完整快照中，训练资格暂停，需重新确认远端与文件证据",
                "qualification_invalidated_reason": "remote_weight_unobserved",
                "qualification_invalidated_at": utc_now(),
                "qualification_recoverable": True,
            }
        return {}
    return {}


def _published_local_versions(
    data_dir: Path | None, provider: str, project_id: str | None,
) -> Dict[str, str]:
    """Map an already-published remote version to its local version id.

    Missing store is an explicit empty mapping. An existing but unreadable or
    schema-incompatible store raises: treating that as "no mapping" could import
    a duplicate version for an already published local version.
    """
    if data_dir is None:
        return {}
    database_path = Path(data_dir) / "external_algorithm_publish" / "publications.sqlite3"
    if not database_path.is_file():
        if database_path.parent.exists():
            raise RuntimeError("external-publication store is not initialized")
        return {}
    try:
        with sqlite3.connect(
            f"{database_path.resolve().as_uri()}?mode=ro", uri=True,
        ) as database:
            rows = database.execute(
                "SELECT algorithm_id, version_id, external_algo_version_id "
                "FROM external_version_publications WHERE provider=? "
                "AND project_id=? AND external_algo_version_id<>''",
                (provider, str(project_id or "")),
            ).fetchall()
    except sqlite3.Error as error:
        raise RuntimeError(f"external-publication mapping unavailable: {error}") from error
    grouped: Dict[str, set[str]] = {}
    for algorithm_id, version_id, remote in rows:
        grouped.setdefault(str(remote), set()).add(
            f"{algorithm_id}::{version_id}"
        )
    conflicts = {remote: values for remote, values in grouped.items() if len(values) > 1}
    if conflicts:
        raise RuntimeError(
            "external-publication mapping conflict: " + repr(sorted(conflicts))
        )
    return {remote: next(iter(values)) for remote, values in grouped.items()}


def _history_cursor_path(data_dir: Path, provider: str, project_id: str) -> Path:
    key = "".join(
        character if character.isalnum() or character in "._-" else "_"
        for character in f"{provider}-{project_id}"
    )
    return Path(data_dir) / "external_history_sync" / f"{key}.json"


def _connection_fingerprint(client: Any) -> str:
    """Identify the connection/tenant without persisting a credential.

    A cursor from another base URL or account must never be resumed: the remote
    product/version order belongs to that tenant, not to this one.
    """
    base = str(getattr(client, "base_url", "") or "").strip().lower()
    account = str(getattr(client, "access_key", "") or "").strip()
    if not base and not account:
        return ""
    return hashlib.sha256(f"{base}\n{account}".encode("utf-8")).hexdigest()


def _read_history_cursor(
    path: Path, provider: str, project_id: str, connection_fingerprint: str = "",
) -> Optional[Dict[str, Any]]:
    """Resume state belongs to one provider, project and connection."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        not isinstance(value, dict)
        or value.get("schema") != 1
        or str(value.get("provider") or "") != provider
        or str(value.get("project_id") or "") != project_id
    ):
        return None
    if connection_fingerprint and str(value.get("connection_fingerprint") or "") != connection_fingerprint:
        return None
    return value


def _write_history_cursor(
    path: Path, provider: str, project_id: str, product_id: str, version_id: str,
    connection_fingerprint: str = "",
) -> None:
    atomic_write_json(path, {
        "schema": 1,
        "provider": provider,
        "project_id": project_id,
        "connection_fingerprint": connection_fingerprint,
        "last_product_id": product_id,
        "last_version_id": version_id,
        "updated_at": utc_now(),
    })


def _discard_history_cursor(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def sync_external_history(
    *,
    algorithms_path: Path,
    client: Any,
    products: Iterable[Mapping[str, Any]],
    data_dir: Path | None = None,
    project_id: str | None = None,
    provider: str = PROVIDER_CHANGLIAN,
    synced_at: Optional[str] = None,
    max_versions: int = 5000,
    max_weights: int = 20000,
    remote_snapshot: Mapping[str, Any] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Dict[str, int]:
    """Import every remote version and weight identity into the local algorithm owner.

    Records are metadata-only until a trusted download registers a file. Existing
    local versions keep their local id and current pointer; remote history never
    becomes a training success or a fabricated PT artifact.
    """
    if remote_snapshot is not None:
        version_loader = remote_snapshot['versions'].__getitem__
        weight_loader = remote_snapshot['weights'].__getitem__
    else:
        version_loader = getattr(client, "version_list_by_product", None)
        weight_loader = getattr(client, "weight_list_by_version", None)
    if not callable(version_loader) or not callable(weight_loader):
        return {"versions": 0, "weights": 0, "versions_imported": 0, "weights_imported": 0}
    synced_at = synced_at or utc_now()
    repository = open_algorithm_repository(Path(algorithms_path))
    try:
        published = _published_local_versions(data_dir, provider, project_id)
    except RuntimeError:
        return {"versions": 0, "weights": 0, "versions_imported": 0, "weights_imported": 0, "history_errors": 1, "weights_unknown": 0, "truncated": 0}
    counts = {"versions": 0, "weights": 0, "versions_imported": 0, "weights_imported": 0, "history_errors": 0, "weights_unknown": 0, "connection_conflicts": 0, "truncated": 0}
    connection_fingerprint = _connection_fingerprint(client)
    product_rows = [row for row in products if _product_id(row)]
    cursor_path = (
        _history_cursor_path(data_dir, provider, project_id)
        if data_dir is not None and project_id and remote_snapshot is None else None
    )
    cursor = (
        _read_history_cursor(cursor_path, provider, project_id, connection_fingerprint)
        if cursor_path else None
    )
    resume_product = str((cursor or {}).get("last_product_id") or "")
    resume_version = str((cursor or {}).get("last_version_id") or "")
    if resume_product and resume_product not in {_product_id(row) for row in product_rows}:
        # The remote product list changed; restart the pass instead of skipping data.
        resume_product = resume_version = ""
    resuming = bool(resume_product)
    seen_versions = 0
    seen_weights = 0
    last_product = ""
    last_version = ""
    truncated = False
    for raw_product in product_rows:
        if should_cancel and should_cancel():
            raise InterruptedError('external migration cancelled')
        pid = _product_id(raw_product)
        if resuming:
            if pid != resume_product:
                continue
            resuming = False
        algorithm_id = _stable_external_id(provider, pid)
        algorithm = repository.read_one(algorithm_id)
        if not isinstance(algorithm, dict):
            continue
        stored_fingerprint = str(algorithm.get("external_connection_fingerprint") or "")
        if (
            connection_fingerprint and stored_fingerprint
            and stored_fingerprint != connection_fingerprint
        ):
            # The same remote product id under another connection/tenant must not
            # overwrite or extend the algorithm that belongs to the first one.
            counts["connection_conflicts"] += 1
            continue
        existing = {
            str(_value_from(row, "external_version_id") or ""): row
            for row in algorithm.get("versions", [])
            if isinstance(row, Mapping) and _value_from(row, "external_version_id")
        }
        local_versions = {
            str(row.get("id")): row for row in algorithm.get("versions", [])
            if isinstance(row, Mapping)
        }
        for remote_id, local in published.items():
            algorithm_part, _, version_part = local.partition("::")
            if algorithm_part == algorithm_id and version_part in local_versions:
                existing.setdefault(remote_id, local_versions[version_part])
        try:
            version_rows = _validated_external_items(
                version_loader(pid),
                id_resolver=lambda row: _value_from(row, "algoVersionId", "id"),
                error_code="EXTERNAL_VERSION_ID_MISSING",
                entity_name=f"算法产品 {pid} 的版本",
            )
        except Exception:
            counts["history_errors"] += 1
            # Advance past a failing product so one remote error cannot block
            # the remaining history; the next full pass retries it.
            last_product, last_version = pid, ""
            continue
        start = 0
        if resume_version and pid == resume_product:
            start = next(
                (index + 1 for index, row in enumerate(version_rows)
                 if str(_value_from(row, "algoVersionId", "id") or "") == resume_version),
                0,
            )
            resume_version = ""
        for raw_version in version_rows[start:]:
            if should_cancel and should_cancel():
                raise InterruptedError('external migration cancelled')
            if seen_versions >= max_versions:
                truncated = True
                break
            seen_versions += 1
            external_version_id = str(_value_from(raw_version, "algoVersionId", "id") or "")
            if not external_version_id:
                continue
            weights: list[Dict[str, Any]] = []
            weights_failed = False
            try:
                weight_rows = _validated_external_items(
                    weight_loader(external_version_id),
                    id_resolver=lambda row: _value_from(row, "weightId", "id"),
                    error_code="EXTERNAL_WEIGHT_ID_MISSING",
                    entity_name=f"算法版本 {external_version_id} 的权重",
                )
            except Exception:
                counts["history_errors"] += 1
                counts["weights_unknown"] += 1
                weights_failed = True
                weight_rows = []
            for raw_weight in weight_rows:
                seen_weights += 1
                weight_id = str(_value_from(raw_weight, "weightId", "id") or "")
                if not weight_id:
                    continue
                bound_version = str(_value_from(raw_weight, "algoVersionId", "versionId") or "")
                if bound_version and bound_version != external_version_id:
                    continue
                weights.append({
                    "weight_id": weight_id,
                    "compute_platform_id": str(_value_from(raw_weight, "computePlatformId") or ""),
                    "compute_platform_code": str(_value_from(raw_weight, "computePlatformCode") or ""),
                    "chip_code": str(_value_from(raw_weight, "chipCode") or ""),
                    "file_name": str(_value_from(raw_weight, "fileName") or ""),
                    "file_path": str(_value_from(raw_weight, "filePath") or ""),
                    "file_sha256": str(_value_from(raw_weight, "fileSha256") or "").lower(),
                    "file_size": _value_from(raw_weight, "fileSize"),
                    "image_width": _value_from(raw_weight, "imageWidth"),
                    "image_height": _value_from(raw_weight, "imageHeight"),
                    "yolo_version": str(_value_from(raw_weight, "yoloVersion") or ""),
                    "tags": list(_value_from(raw_weight, "tags") or []),
                    "external_created_at": str(_value_from(raw_weight, "createTime") or ""),
                    "external_updated_at": str(_value_from(raw_weight, "updateTime") or ""),
                    "download_status": "REMOTE_ONLY",
                    "artifact_verified": False,
                })
            counts["weights"] += len(weights)
            payload = {
                "name": str(_value_from(raw_version, "versionName", "versionNo") or external_version_id),
                "version_name": str(_value_from(raw_version, "versionName") or ""),
                "version_no": str(_value_from(raw_version, "versionNo") or ""),
                "source_type": "EXTERNAL_IMPORT",
                "source_provider": provider,
                "external_version_id": external_version_id,
                "external_version_no": str(_value_from(raw_version, "versionNo") or ""),
                "external_version_name": str(_value_from(raw_version, "versionName") or ""),
                "external_product_id": pid,
                "external_analysis_id": str(_value_from(raw_version, "analysisId") or ""),
                "external_created_at": str(_value_from(raw_version, "createTime") or ""),
                "external_updated_at": str(_value_from(raw_version, "updateTime") or ""),
                "external_last_synced_at": synced_at,
                "external_weights": weights,
                "external_weight_count": len(weights),
                "external_weights_status": "UNKNOWN" if weights_failed else "OBSERVED",
                "training_status": "IMPORTED",
                "artifact_verified": False,
                "training_eligible": False,
                # Source identity is a separate fact from training eligibility:
                # an imported version never degrades into a plain local model.
                "model_origin": "external_import",
            }
            try:
                current = existing.get(external_version_id)
                if current is None:
                    published_local = str(published.get(external_version_id) or "")
                    published_algorithm, _, published_version = published_local.partition("::")
                    if published_algorithm == algorithm_id and published_version in local_versions:
                        current = local_versions[published_version]
                        existing[external_version_id] = current
                if current:
                    from contextlib import nullcontext
                    from .model_artifacts import model_delivery_version_fence

                    version_id = str(current["id"])
                    fence = (
                        model_delivery_version_fence(data_dir, project_id, algorithm_id, version_id)
                        if data_dir is not None and project_id else nullcontext()
                    )
                    with fence:
                        # The history fetch runs outside the delivery fence. Merge against
                        # the latest stored row so an intervening worker commit survives.
                        live = repository.read_one(algorithm_id) or {}
                        current = next(
                            (row for row in live.get("versions") or [] if str(row.get("id") or "") == version_id),
                            current,
                        )
                        remote_only = {
                            key: value for key, value in payload.items()
                            if key not in {
                                "training_status", "artifact_verified", "training_eligible",
                                "external_weights", "external_weight_count",
                                "model_origin",
                            }
                        }
                        if str(current.get("source_type") or "").upper() not in {
                            "EXTERNAL_IMPORT", "EXTERNAL",
                        }:
                            for key in ("source_type", "name", "version_name", "version_no"):
                                remote_only.pop(key, None)
                        # External history may update the remote relationship and
                        # weights, but it must never rewrite a proven local
                        # training identity into external_import.
                        from .model_provenance import has_local_training_evidence
                        if has_local_training_evidence(current):
                            remote_only["model_origin"] = "local_training"
                            remote_only.pop("source_type", None)
                        if not weights_failed:
                            merged_weights = _merge_remote_weight_state(
                                weights, current.get("external_weights") or [],
                                snapshot_complete=not truncated,
                            )
                            remote_only["external_weights"] = merged_weights
                            remote_only["external_weight_count"] = len(merged_weights)
                            invalidation = _version_qualification_invalidation(
                                current, merged_weights,
                            )
                            if invalidation:
                                remote_only.update(invalidation)
                        repository.patch_version(
                            algorithm_id, str(current.get("id")), remote_only, now=synced_at,
                        )
                else:
                    payload["id"] = _stable_external_id(provider, f"version:{external_version_id}")
                    payload.update(_version_qualification_invalidation({}, weights))
                    try:
                        repository.attach_version(algorithm_id, payload, make_current=False)
                    except PlatformError as error:
                        if error.code != "ALGORITHM_VERSION_ID_DUPLICATED":
                            raise
                        live = repository.read_one(algorithm_id) or {}
                        duplicate = next(
                            (row for row in live.get("versions") or []
                             if str(row.get("id") or "") == str(payload["id"])),
                            None,
                        )
                        if isinstance(duplicate, Mapping):
                            from .model_provenance import has_local_training_evidence
                            if has_local_training_evidence(duplicate):
                                protected = {
                                    "model_origin", "source_type", "training_status",
                                    "artifact_verified", "training_eligible", "label_schema",
                                    "label_codes", "training_lineage", "snapshot_id",
                                }
                                payload = {key: value for key, value in payload.items()
                                           if key not in protected}
                                payload["model_origin"] = "local_training"
                        from .model_artifacts import model_delivery_version_fence
                        from contextlib import nullcontext
                        fence = (
                            model_delivery_version_fence(
                                data_dir, project_id, algorithm_id, payload["id"],
                            )
                            if data_dir is not None and project_id else nullcontext()
                        )
                        with fence:
                            repository.patch_version(
                                algorithm_id, payload["id"], payload, now=synced_at,
                            )
                    existing[external_version_id] = {"id": payload["id"]}
            except PlatformError as error:
                if error.code not in {"ALGORITHM_VERSION_RETIRED", "RETIREMENT_IN_PROGRESS"}:
                    raise
                if error.code == "RETIREMENT_IN_PROGRESS":
                    counts["history_errors"] += 1
                # The authority refused this version. Advance the observation
                # cursor without counting it as an imported version.
                last_product, last_version = pid, external_version_id
                if seen_weights >= max_weights:
                    truncated = True
                    break
                continue
            counts["versions"] += 1
            counts["versions_imported"] += 1
            counts["weights_imported"] += len(weights)
            last_product, last_version = pid, external_version_id
            if seen_weights >= max_weights:
                truncated = True
                break
        if truncated:
            break
    if cursor_path is not None:
        if truncated and last_product:
            _write_history_cursor(
                cursor_path, provider, project_id, last_product, last_version,
                connection_fingerprint,
            )
        elif not truncated:
            _discard_history_cursor(cursor_path)
    counts["truncated"] = 1 if truncated else 0
    counts["pass_completed"] = 0 if truncated else 1
    return counts


class ExternalAlgorithmLocalPurger:
    """Shared legacy identity helpers; execution moved to the Durable handler."""

    def __init__(self, data_dir: Path, secret_store_factory: Callable[[], Any]):
        self.data_dir = Path(data_dir)
        self.secret_store_factory = secret_store_factory

    def model_service(self):
        from .model_artifacts import ModelArtifactService
        from .storage import open_default_storage_source_repository
        return ModelArtifactService(
            data_dir=self.data_dir, project_dir=lambda pid: self._project_root(pid),
            algorithms_file=lambda pid: self._project_root(pid) / "algorithms.json",
            storage_sources_factory=lambda: open_default_storage_source_repository(self.data_dir),
            storage_credentials_factory=lambda: SecretCredentialStore(self.secret_store_factory()),
        )

    def _project_root(self, project_id: str) -> Path:
        return self.data_dir / "projects" / str(project_id)

    @staticmethod
    def _deploy_algorithm_id(job: Mapping[str, Any]) -> str:
        source = job.get("source_meta") if isinstance(job.get("source_meta"), Mapping) else {}
        trace = job.get("source_trace") if isinstance(job.get("source_trace"), Mapping) else {}
        direct = str(
            source.get("algorithm_id")
            or trace.get("algorithm_id")
            or job.get("algorithm_id")
            or ""
        ).strip()
        if direct:
            return direct
        source_id = str(job.get("source_id") or "")
        if source_id.startswith("version::"):
            parts = source_id.split("::", 2)
            if len(parts) >= 3:
                return str(parts[1])
        return ""

    @staticmethod
    def _training_algorithm_id(job: Mapping[str, Any], payload: Mapping[str, Any] | None = None) -> str:
        payload = payload if isinstance(payload, Mapping) else {}
        return str(
            job.get("asset_algorithm_id")
            or job.get("algorithm_asset_id")
            or payload.get("algorithm_asset_id")
            or payload.get("asset_algorithm_id")
            or ""
        ).strip()

    def purge(self, project_id: str, algorithm: Mapping[str, Any]) -> Dict[str, int]:
        # Destructive synchronous reconciliation is retired. The durable handler
        # is the sole execution owner after verified confirmation has committed.
        raise PlatformError("EXTERNAL_ALGORITHM_DURABLE_CLEANUP_REQUIRED", "请通过已确认删除的持久清理任务执行",
                            "", "缺失产品只能标记待核验，不能直接清理。", 409)



def algorithm_is_external_readonly(algorithms_path: Path, algorithm_id: str) -> bool:
    row = next(
        (item for item in list_algorithms(Path(algorithms_path)) if str(item.get("id")) == str(algorithm_id)),
        None,
    )
    return bool(
        row
        and str(row.get("source_type") or "").upper() == SOURCE_EXTERNAL
        and row.get("master_data_readonly") is True
    )


def assert_algorithm_mutable(algorithms_path: Path, algorithm_id: str) -> None:
    if algorithm_is_external_readonly(algorithms_path, algorithm_id):
        raise PlatformError(
            "EXTERNAL_ALGORITHM_READONLY",
            "外部平台算法主数据为只读",
            "该算法来自新畅联，名称、品目和基础属性必须在新畅联维护。",
            "请在新畅联修改后回到“配置中心 → 平台对接”执行同步。",
            409,
        )


def resolve_external_training_analysis(algorithm: Mapping[str, Any] | None, requested_analysis_id: Any = "") -> str:
    if not algorithm:
        return ""
    if str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL:
        return ""
    if str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN:
        return ""
    if algorithm.get("external_active") is False:
        raise PlatformError(
            "EXTERNAL_ALGORITHM_INACTIVE",
            "该外部算法已下架，不能新建训练任务",
            str(algorithm.get("name") or algorithm.get("id") or ""),
            "历史训练和版本仍可查看；如需继续训练，请先在新畅联恢复该算法产品并重新同步。",
            409,
        )
    summaries = [
        row for row in (algorithm.get("external_analyses") or [])
        if isinstance(row, dict) and str(row.get("analysis_id") or "").strip()
    ]
    explicit_visual_ids = [
        str(row.get("analysis_id") or "")
        for row in summaries
        if _analysis_is_visual(row) and _analysis_is_enabled(row)
    ]
    # Training eligibility must be provable from the synced analysis details.
    # external_analysis_ids alone is not sufficient because it does not prove
    # both official conditions (status=1 AND analysisType=1).
    analysis_ids = explicit_visual_ids
    default_id = str(algorithm.get("external_analysis_id") or "").strip()
    if default_id and analysis_ids and default_id not in analysis_ids:
        default_id = ""
    requested = str(requested_analysis_id or "").strip()

    all_analysis_ids = {str(row.get("analysis_id") or "") for row in summaries}
    if requested and requested in all_analysis_ids and requested not in analysis_ids:
        raise PlatformError(
            "EXTERNAL_ANALYSIS_NOT_VISUAL",
            "所选分析方式不是可训练的视觉智能分析",
            requested,
            "YOLO 训练只允许绑定新畅联中 status=1 且 analysisType=1 的分析方式。",
            409,
        )
    if requested and analysis_ids and requested not in analysis_ids:
        raise PlatformError(
            "EXTERNAL_ANALYSIS_INVALID",
            "所选分析方式不属于当前算法产品的可训练视觉分析",
            requested,
            "请刷新新畅联主数据后重新选择分析方式。",
            409,
        )
    if not analysis_ids:
        raise PlatformError(
            "EXTERNAL_VISUAL_ANALYSIS_MISSING",
            "当前算法产品没有可训练的视觉智能分析方式",
            str(algorithm.get("name") or algorithm.get("id") or ""),
            "请在新畅联确认该分析方式同时满足 status=1 且 analysisType=1 后重新同步。",
            409,
        )
    if len(analysis_ids) > 1 and not requested:
        raise PlatformError(
            "EXTERNAL_ANALYSIS_REQUIRED",
            "当前算法存在多个可训练视觉分析方式，请选择本次训练绑定的分析方式",
            str(algorithm.get("name") or algorithm.get("id") or ""),
            "请在创建训练任务时选择具体视觉分析方式。",
            409,
        )
    return requested or default_id or analysis_ids[0]


def assert_external_algorithm_master_data_current(data_dir: Path, algorithm: Mapping[str, Any] | None) -> None:
    if not algorithm:
        return
    if str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL:
        return
    if str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN:
        return
    cache = ExternalPlatformRepository(Path(data_dir)).cache()
    expected = str(cache.get("master_data_digest") or "").strip()
    actual = str(algorithm.get("external_master_data_digest") or "").strip()
    if expected and actual and actual == expected:
        return
    raise PlatformError(
        "EXTERNAL_MASTER_DATA_STALE",
        "当前算法的畅联云主数据需要重新同步",
        str(algorithm.get("name") or algorithm.get("id") or ""),
        "请到“配置中心 → 平台对接”执行“立即同步”，再重新创建训练任务。",
        409,
    )


def assert_local_algorithm_create_allowed(data_dir: Path) -> None:
    """Compatibility hook: independent local algorithms may always be created.

    External *existing* algorithms remain read-only under
    ``assert_algorithm_mutable``; local creation never queries a provider.
    """
    return None


def resolve_base_from_versions(versions_source: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Pure version/base resolution shared by the read API and task creation."""
    versions = [dict(row) for row in versions_source if isinstance(row, Mapping)]
    ordered = sorted(versions, key=_version_sort_key, reverse=True)
    unorderable = [
        str(row.get("id") or "") for row in versions if _version_sort_key(row)[0] == 0
    ]

    def brief(row):
        if row is None:
            return None
        return {
            "version_id": str(row.get("id") or ""),
            "version_name": str(row.get("version_name") or ""),
            "version_no": str(row.get("version_no") or row.get("external_version_no") or ""),
            "source_type": str(row.get("source_type") or ""),
            "model_origin": str(row.get("model_origin") or ""),
            "training_status": str(row.get("training_status") or ""),
            "pretrained_ready": row.get("pretrained_ready") is True,
        }

    def base_readiness(row):
        if is_trainable_version(row, "ultralytics"):
            return True, ""
        from .model_provenance import is_external_version
        if is_external_version(row):
            weights = [weight for weight in row.get("external_weights") or []
                       if isinstance(weight, Mapping)]
            if len(_visible_pt_weight_ids(weights)) > 1 or row.get("pretrained_source_conflict"):
                return False, "PT_NOT_READY:PT_SOURCE_CONFLICT"
            if row.get("pretrained_ready") is True:
                if row.get("pretrained_file_missing"):
                    return False, "PT_NOT_READY:LOCAL_FILE_MISSING"
                return True, ""
            states = sorted({
                str(weight.get("download_status") or "")
                for weight in weights
                if classify_external_weight(weight)["role"] == WEIGHT_ROLE_PT
            } - {""})
            if str(row.get("pretrained_security_status") or ""):
                states.append(str(row["pretrained_security_status"]))
            if not _visible_pt_weight_ids(weights):
                states.append("WEIGHT_MISSING")
            detail = "PT_NOT_READY" + ((":" + ",".join(states)) if states else "")
            if str(row.get("qualification_invalidated_reason") or ""):
                detail += ":QUALIFICATION_INVALIDATED"
            return False, detail
        return False, "VERSION_NOT_TRAINABLE"

    latest = ordered[0] if ordered else None
    latest_failure = base_readiness(latest)[1] if latest is not None else ""
    ready_rows = [row for row in ordered if base_readiness(row)[0]]
    latest_ready = ready_rows[0] if ready_rows else None
    effective = None
    blocked_reason = ""
    if latest is None:
        blocked_reason = "NO_HISTORY"
    elif latest_ready is not None and latest_ready is latest:
        effective = latest
    elif latest_ready is not None:
        blocked_reason = "LATEST_NOT_TRAINABLE"
    else:
        blocked_reason = "NO_TRAINABLE_VERSION"
    if latest is not None and _version_sort_key(latest)[0] == 0:
        blocked_reason = "VERSION_ORDER_UNKNOWN"
    return {
        "latest_version": brief(latest),
        "latest_trainable_version": brief(latest_ready),
        "effective_base_version": brief(effective),
        "blocked_reason": blocked_reason,
        "latest_block_detail": "" if effective is not None else latest_failure,
        "unorderable_version_ids": unorderable,
        "version_count": len(versions),
    }


class ExternalAlgorithmPlatformService:
    def __init__(
        self,
        *,
        data_dir: Path,
        secret_store_factory: Callable[[], Any],
        client_factory: Callable[..., ChangLianClient] = ChangLianClient,
        local_purger: Any | None = None,
        thread_factory: Callable[..., Any] = threading.Thread,
        task_repository_factory: Callable[[], Any] | None = None,
        task_artifacts_factory: Callable[[], Any] | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.repository = ExternalPlatformRepository(self.data_dir)
        self.secret_store_factory = secret_store_factory
        self.client_factory = client_factory
        self.audit = IntegrationAuditRepository(self.data_dir)
        self.local_purger = local_purger or ExternalAlgorithmLocalPurger(
            self.data_dir, secret_store_factory,
        )
        self.thread_factory = thread_factory
        # Optional durable task runtime used by the automatic weight-download
        # dispatcher. It is injected by the Worker/router that already owns those
        # collaborators; the service never constructs a second task store.
        self.task_repository_factory = task_repository_factory
        self.task_artifacts_factory = task_artifacts_factory
        self._shared_bearer_cache = _SharedChangLianBearer()

    def _credential_store(self) -> SecretCredentialStore:
        return SecretCredentialStore(self.secret_store_factory())

    def _model_service(self):
        from .model_artifacts import ModelArtifactService
        from .storage import open_default_storage_source_repository
        return ModelArtifactService(
            data_dir=self.data_dir,
            project_dir=lambda pid: self.data_dir / "projects" / str(pid),
            algorithms_file=lambda pid: self.data_dir / "projects" / str(pid) / "algorithms.json",
            storage_sources_factory=lambda: open_default_storage_source_repository(self.data_dir),
            storage_credentials_factory=lambda: SecretCredentialStore(self.secret_store_factory()),
        )

    def _sync_lock(self, project_id: str) -> FileLock:
        digest = hashlib.sha256(str(project_id).encode("utf-8")).hexdigest()[:20]
        return FileLock(str(self.repository.root / f".sync-{digest}.lock"), timeout=0)

    def _new_sync_operation(
        self,
        project_id: str,
        sync_type: Literal["manual", "auto"],
    ) -> Dict[str, Any]:
        started_at = utc_now()
        operation_id = hashlib.sha256(
            f"{project_id}:{sync_type}:{started_at}:{time.time_ns()}".encode()
        ).hexdigest()[:20]
        return {
            "schema_version": SYNC_OPERATION_SCHEMA_VERSION,
            "id": operation_id,
            "operation_id": operation_id,
            "project_id": str(project_id),
            "provider": "changlian",
            "sync_type": sync_type,
            "trigger_source": sync_type,
            "status": "queued",
            "started_at": started_at,
            "updated_at": started_at,
            "finished_at": None,
            "current_phase": "queued",
            "processed_products": 0,
            "total_products": None,
            "last_request_duration_ms": None,
            "success_count": 0,
            "error_count": 0,
            "counts": {},
            "error": "",
            "detail": "",
        }

    def current_sync_operation(self, project_id: str) -> Dict[str, Any] | None:
        operation = self.repository.sync_operation(project_id)
        if not isinstance(operation, dict):
            return None
        if str(operation.get("status") or "") not in SYNC_OPERATION_ACTIVE_STATUSES:
            return operation

        # A live sync always owns the cross-process project lock. Give a newly
        # queued background thread a short start window, then fail-closed any
        # persisted RUNNING/QUEUED state whose lock is no longer held after a
        # process restart.
        updated_at = str(operation.get("updated_at") or operation.get("started_at") or "")
        try:
            stamp = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age_seconds = max(0.0, (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            age_seconds = 999.0
        if age_seconds < 5.0:
            return operation

        probe = self._sync_lock(project_id)
        try:
            probe.acquire(timeout=0)
        except Timeout:
            return operation
        else:
            try:
                failed = self._update_sync_operation(
                    project_id,
                    str(operation.get("operation_id") or operation.get("id") or ""),
                    status="failed",
                    current_phase="failed",
                    finished_at=utc_now(),
                    error="同步任务已中断",
                    detail="检测到持久同步状态仍为运行中，但项目同步锁已释放；服务可能在同步期间重启。",
                    error_count=max(1, int(operation.get("error_count") or 0)),
                ) or operation
                if str(failed.get("status") or "") == "failed":
                    self.repository.append_history(failed)
                return failed
            finally:
                probe.release()

    def _update_sync_operation(
        self,
        project_id: str,
        operation_id: str,
        **patch: Any,
    ) -> Dict[str, Any] | None:
        return self.repository.update_sync_operation(project_id, operation_id, patch)

    def _assert_sync_active(self) -> None:
        config = self.repository.config()
        if str(config.get("mode") or "local") != "external":
            raise PlatformError(
                "EXTERNAL_PLATFORM_NOT_ACTIVE",
                "当前未启用外部算法主数据",
                "算法主数据来源仍为“本平台”。",
                "请先切换为“外部平台 / 新畅联”并保存。",
                409,
            )

    def external_integration_enabled(self) -> bool:
        return str(self.repository.config().get("mode") or "local") == "external"

    def start_sync(
        self,
        *,
        project_id: str,
        algorithms_path: Path,
        sync_type: Literal["manual", "auto"] = "manual",
    ) -> Dict[str, Any]:
        """Start one background sync operation or return the already-active one.

        Manual HTTP and automatic scheduling share the same persisted operation
        contract. The actual master-data executor remains sync().
        """
        self._assert_sync_active()
        self.current_sync_operation(project_id)
        operation = self._new_sync_operation(project_id, sync_type)
        claimed, current = self.repository.claim_sync_operation(project_id, operation)
        if not claimed:
            return {"ok": True, "accepted": False, "operation": current}

        def runner() -> None:
            try:
                self.sync(
                    project_id=project_id,
                    algorithms_path=algorithms_path,
                    sync_type=sync_type,
                    operation_id=str(operation["operation_id"]),
                )
            except Exception:
                # sync() persists both operation failure truth and history.
                return

        thread = self.thread_factory(
            target=runner,
            name=f"external-sync-{str(project_id)[:20]}",
            daemon=True,
        )
        try:
            thread.start()
        except Exception as error:
            failed = self._update_sync_operation(
                project_id,
                str(operation["operation_id"]),
                status="failed",
                current_phase="failed",
                finished_at=utc_now(),
                error="同步后台任务启动失败",
                detail=str(error)[:1000],
                error_count=1,
            ) or operation
            self.repository.append_history(failed)
            raise PlatformError(
                "EXTERNAL_PLATFORM_SYNC_START_FAILED",
                "新畅联同步后台任务启动失败",
                str(error),
                "请检查服务运行状态后重试。",
                500,
            ) from error
        return {"ok": True, "accepted": True, "operation": current}

    def public_config(self) -> Dict[str, Any]:
        config = self.repository.config()
        ref = str(config.get("credential_ref") or DEFAULT_CONFIG["credential_ref"])
        state = self._credential_store().public_state(ref)
        cache = self.repository.cache()
        history = self.repository.history()
        last = history[0] if history else None
        return {
            "schema_version": config.get("schema_version"),
            "mode": config.get("mode", "local"),
            "provider": config.get("provider", "changlian"),
            "provider_name": "新畅联" if config.get("provider") == "changlian" else config.get("provider"),
            "base_url": config.get("base_url", ""),
            "auto_sync_enabled": bool(config.get("auto_sync_enabled")),
            "auto_sync_interval_seconds": int(config.get("auto_sync_interval_seconds") or DEFAULT_AUTO_SYNC_INTERVAL_SECONDS),
            "auto_sync_schedule_local_times": list(AUTO_SYNC_SCHEDULE_LOCAL_TIMES),
            "auto_sync_timezone": AUTO_SYNC_TIMEZONE_NAME,
            "auto_publish_enabled": bool(config.get("auto_publish_enabled")),
            "auth_mode": "test_sign_bridge",
            "business_auth_mode": "authorization_bearer",
            "credentials": state,
            "api_documents": changlian_api_documents(),
            "api_document_summary": {
                "total": len(CHANG_LIAN_API_DOCUMENTS),
                "wired": sum(1 for item in CHANG_LIAN_API_DOCUMENTS if item.get("status") == "wired"),
                "documented": sum(1 for item in CHANG_LIAN_API_DOCUMENTS if item.get("status") == "documented"),
                "reference": sum(1 for item in CHANG_LIAN_API_DOCUMENTS if item.get("status") == "reference"),
            },
            "endpoints": config.get("endpoints") or asdict(ChangLianEndpoints()),
            "updated_at": config.get("updated_at"),
            "last_sync": last,
            "cache": {
                "synced_at": cache.get("synced_at"),
                "master_data_digest": cache.get("master_data_digest"),
                "category_count": len(cache.get("categories") or []),
                "product_count": len(cache.get("products") or []),
                "analysis_count": sum(len(rows) for rows in (cache.get("analyses_by_product") or {}).values()),
                "compute_platform_count": len(cache.get("compute_platforms") or []),
            },
        }

    def readiness(self, *, algorithms_path: Optional[Path] = None) -> Dict[str, Any]:
        public = self.public_config()
        cache = self.repository.cache()
        history = self.repository.history()
        last_sync = history[0] if history else {}
        credentials = public.get("credentials") if isinstance(public.get("credentials"), dict) else {}
        categories = list(cache.get("categories") or [])
        products = list(cache.get("products") or [])
        analyses_by_product = cache.get("analyses_by_product") or {}
        compute_platforms = list(cache.get("compute_platforms") or [])
        analysis_count = sum(
            len(rows) for rows in analyses_by_product.values()
            if isinstance(rows, list)
        )
        trainable_analysis_count = sum(
            len(_visual_analysis_rows(rows))
            for rows in analyses_by_product.values()
            if isinstance(rows, list)
        )
        external_rows: list[Dict[str, Any]] = []
        if algorithms_path is not None:
            try:
                external_rows = [
                    dict(row)
                    for row in list_algorithms(Path(algorithms_path))
                    if str(row.get("provider_type") or "").upper() == PROVIDER_CHANGLIAN
                    and str(row.get("source_type") or "").upper() == SOURCE_EXTERNAL
                ]
            except Exception:
                external_rows = []
        active_external = [row for row in external_rows if row.get("external_active") is not False]
        trainable_external = [
            row for row in active_external
            if _visual_analysis_rows(
                [
                    item for item in (row.get("external_analyses") or [])
                    if isinstance(item, Mapping)
                ]
            )
        ]
        current_master_digest = str(cache.get("master_data_digest") or "").strip()
        stale_external = [
            row for row in trainable_external
            if not current_master_digest
            or str(row.get("external_master_data_digest") or "").strip() != current_master_digest
        ]

        checks = [
            {
                "key": "human_login",
                "name": "人员登录账号",
                "status": "not_required",
                "detail": "系统对接不使用人员用户名/密码；内部 API 使用 AccessKey / AccessSecret 应用鉴权。",
            },
            {
                "key": "external_mode",
                "name": "外部平台模式",
                "status": "ready" if public.get("mode") == "external" else "blocked",
                "detail": "已启用新畅联" if public.get("mode") == "external" else "当前仍是本地主数据模式",
            },
            {
                "key": "base_url",
                "name": "API 服务地址",
                "status": "ready" if str(public.get("base_url") or "").strip() else "blocked",
                "detail": str(public.get("base_url") or "") or "尚未配置",
            },
            {
                "key": "credentials",
                "name": "应用凭据",
                "status": "ready" if bool(credentials.get("configured")) else "blocked",
                "detail": (
                    f"已配置 · {credentials.get('backend') or 'secure-store'}"
                    if credentials.get("configured")
                    else ("安全存储不可用" if credentials.get("available") is False else "尚未配置 AccessKey / AccessSecret")
                ),
            },
            {
                "key": "last_sync",
                "name": "最近主数据同步",
                "status": "ready" if last_sync.get("status") == "success" else "blocked",
                "detail": (
                    str(last_sync.get("finished_at") or last_sync.get("started_at") or "")
                    if last_sync.get("status") == "success"
                    else str(last_sync.get("error") or "尚无成功同步记录")
                ),
            },
            {
                "key": "categories",
                "name": "算法品目",
                "status": "ready" if categories else "blocked",
                "count": len(categories),
            },
            {
                "key": "products",
                "name": "算法产品",
                "status": "ready" if products else "blocked",
                "count": len(products),
            },
            {
                "key": "analyses",
                "name": "产品分析方式",
                "status": "ready" if analysis_count else "blocked",
                "count": analysis_count,
            },
            {
                "key": "trainable_analyses",
                "name": "可训练视觉分析",
                "status": "ready" if trainable_analysis_count else "blocked",
                "count": trainable_analysis_count,
                "detail": "仅统计 status=1 且 analysisType=1 的分析方式",
            },
            {
                "key": "compute_platforms",
                "name": "算力环境",
                "status": "ready" if compute_platforms else "blocked",
                "count": len(compute_platforms),
            },
        ]
        if algorithms_path is not None:
            checks.append({
                "key": "project_algorithms",
                "name": "当前项目畅联云算法",
                "status": "ready" if trainable_external and not stale_external else "blocked",
                "count": len(trainable_external),
                "detail": (
                    f"同步算法 {len(external_rows)} 个，当前可训练 {len(trainable_external)} 个"
                    if trainable_external and not stale_external
                    else (
                        f"有 {len(stale_external)} 个可训练算法仍基于旧主数据，请重新同步当前项目"
                        if stale_external
                        else "当前项目没有 status=1 且 analysisType=1 的畅联云算法"
                    )
                ),
            })

        blocking = [row for row in checks if row.get("status") == "blocked"]
        return {
            "ok": True,
            "ready": not blocking,
            "scope": "master_data_training",
            "provider": "changlian",
            "auth_type": "application_credentials",
            "human_login_required": False,
            "checked_at": utc_now(),
            "checks": checks,
            "blocking_keys": [str(row.get("key") or "") for row in blocking],
        }

    def save(self, payload: ExternalPlatformConfigPayload, *, preserve_mode: bool = False) -> Dict[str, Any]:
        current = self.repository.config()
        ref = str(current.get("credential_ref") or DEFAULT_CONFIG["credential_ref"])
        credential_store = self._credential_store()
        existing = credential_store.get(ref) or {}
        access_key = str(payload.access_key or "").strip()
        access_secret = str(payload.access_secret or "")
        if access_key or access_secret:
            merged = dict(existing)
            if access_key:
                merged["access_key_id"] = access_key
            if access_secret:
                merged["access_secret"] = access_secret
            if not merged.get("access_key_id") or not merged.get("access_secret"):
                raise PlatformError(
                    "EXTERNAL_PLATFORM_CREDENTIAL_INCOMPLETE",
                    "应用凭据不完整",
                    "AccessKey 和 AccessSecret 必须同时可用。",
                    "请同时填写 AccessKey / AccessSecret；已保存的 Secret 留空时会继续沿用。",
                    422,
                )
            credential_store.set(ref, merged)
        self.repository.save_config(
            payload.model_dump(exclude={"access_key", "access_secret"}),
            preserve_mode=preserve_mode,
        )
        self._shared_bearer_cache.invalidate()
        return self.public_config()

    def set_mode(self, payload: ExternalPlatformModePayload) -> Dict[str, Any]:
        self.repository.set_mode(payload.mode)
        self._shared_bearer_cache.invalidate()
        return self.public_config()

    def _client_for_payload(self, payload: Optional[ExternalPlatformConfigPayload] = None) -> ChangLianClient:
        self._assert_sync_active()
        config = self.repository.config()
        provider = str(payload.provider if payload is not None else config.get("provider") or "changlian")
        if provider != "changlian":
            raise PlatformError(
                "EXTERNAL_PLATFORM_PROVIDER_UNSUPPORTED",
                "暂不支持该外部平台",
                provider,
                "当前版本已实现新畅联 Provider；其他平台后续通过 Provider 扩展。",
                422,
            )
        ref = str(config.get("credential_ref") or DEFAULT_CONFIG["credential_ref"])
        stored = self._credential_store().get(ref) or {}
        if payload is None:
            base_url = str(config.get("base_url") or "")
            access_key = str(stored.get("access_key_id") or "")
            access_secret = str(stored.get("access_secret") or "")
            endpoints = ChangLianEndpoints.from_mapping(config.get("endpoints"))
        else:
            # Draft credentials are used only for this request. Blank fields reuse the
            # already-saved credential so the browser never needs to read secrets back.
            base_url = str(payload.base_url or "")
            access_key = str(payload.access_key or "").strip() or str(stored.get("access_key_id") or "")
            access_secret = str(payload.access_secret or "") or str(stored.get("access_secret") or "")
            endpoints = ChangLianEndpoints.from_mapping(payload.endpoints.model_dump())
        client = self.client_factory(
            base_url=base_url,
            access_key=access_key,
            access_secret=access_secret,
            endpoints=endpoints,
            audit_callback=self.audit.record,
        )
        # Only saved provider credentials participate in shared auth. Draft
        # connection tests stay isolated; each client owns its HTTP session.
        if payload is None and isinstance(client, ChangLianClient):
            client._shared_bearer_cache = self._shared_bearer_cache
        if isinstance(client, ChangLianClient):
            client._external_enabled_check = self._assert_sync_active
        return client

    def _client(self) -> ChangLianClient:
        return self._client_for_payload()

    def _append_algorithm_readonly_diagnostics(
        self,
        *,
        client: ChangLianClient,
        steps: list[Dict[str, Any]],
        record: Callable[..., Any],
        products: Any,
        empty_detail: str,
    ) -> None:
        product_rows = products if isinstance(products, list) else []
        if not product_rows:
            for key, name in (
                ("analysis", "产品分析方式"),
                ("analysis_detail", "分析方式详情"),
                ("versions", "算法版本"),
                ("weights", "算法权重"),
            ):
                steps.append({"key": key, "name": name, "status": "skipped", "detail": empty_detail})
            return

        product_id = _product_id(product_rows[0])
        analysis_rows = record(
            "analysis",
            "产品分析方式",
            lambda: _validated_external_items(
                client.analyses(product_id),
                id_resolver=_analysis_id,
                error_code="EXTERNAL_ANALYSIS_ID_MISSING",
                entity_name="产品分析方式",
            ),
            count_items=True,
        )
        analysis_rows = analysis_rows if isinstance(analysis_rows, list) else []
        if analysis_rows:
            record(
                "analysis_detail",
                "分析方式详情",
                lambda: _analysis_detail_truth(
                    client,
                    analysis_rows[0],
                    product_id=product_id,
                ),
            )
        else:
            steps.append({
                "key": "analysis_detail",
                "name": "分析方式详情",
                "status": "skipped",
                "detail": "当前抽查算法产品下没有可验证的分析方式",
            })
        versions = record(
            "versions",
            "算法版本",
            lambda: _validated_external_items(
                client.version_list_by_product(product_id),
                id_resolver=_algo_version_id,
                error_code="EXTERNAL_ALGO_VERSION_ID_MISSING",
                entity_name="算法版本",
            ),
            count_items=True,
        )
        version_rows = versions if isinstance(versions, list) else []
        if not version_rows:
            steps.append({
                "key": "weights",
                "name": "算法权重",
                "status": "skipped",
                "detail": "当前抽查算法产品下没有算法版本",
            })
            return
        algo_version_id = _algo_version_id(version_rows[0])
        record(
            "weights",
            "算法权重",
            lambda: _validated_external_items(
                client.weight_list_by_version(algo_version_id),
                id_resolver=_weight_id,
                error_code="EXTERNAL_WEIGHT_ID_MISSING",
                entity_name="算法权重文件",
            ),
            count_items=True,
        )

    def test_connection(self, payload: Optional[ExternalPlatformConfigPayload] = None) -> Dict[str, Any]:
        client = self._client_for_payload(payload)
        steps: list[Dict[str, Any]] = []

        def record(key: str, name: str, action: Callable[[], Any], *, count_items: bool = False) -> Any:
            try:
                value = action()
                row: Dict[str, Any] = {"key": key, "name": name, "status": "success"}
                if count_items:
                    row["count"] = len(extract_items(value))
                steps.append(row)
                return value
            except Exception as error:
                steps.append({
                    "key": key,
                    "name": name,
                    "status": "failed",
                    "detail": str(getattr(error, "detail", error))[:500],
                })
                return None

        auth = record("auth", "应用鉴权", client.probe)
        if auth is not None:
            record("categories", "算法品目", lambda: flatten_category_tree(client.category_tree()), count_items=True)
            products = record(
                "products",
                "算法产品",
                lambda: _validated_external_items(
                    client.products(),
                    id_resolver=_product_id,
                    error_code="EXTERNAL_PRODUCT_ID_MISSING",
                    entity_name="算法产品",
                ),
                count_items=True,
            )
            record(
                "compute_platforms",
                "算力环境",
                lambda: _validated_compute_platforms(client.compute_platforms()),
                count_items=True,
            )
            self._append_algorithm_readonly_diagnostics(
                client=client,
                steps=steps,
                record=record,
                products=products,
                empty_detail="当前没有可用于连接测试的算法产品",
            )
        return {
            "ok": bool(steps) and all(row.get("status") in {"success", "skipped"} for row in steps),
            "provider": "changlian",
            "provider_name": "新畅联",
            "base_url": normalize_base_url(payload.base_url if payload is not None else self.repository.config().get("base_url")),
            "auth_mode": "test_sign_bridge",
            "tested_at": utc_now(),
            "steps": steps,
        }

    def diagnose(self, payload: Optional[ExternalPlatformConfigPayload] = None) -> Dict[str, Any]:
        client = self._client_for_payload(payload)
        steps: list[Dict[str, Any]] = []

        def record(key: str, name: str, action: Callable[[], Any], *, count_items: bool = False) -> Any:
            try:
                value = action()
                row: Dict[str, Any] = {"key": key, "name": name, "status": "success"}
                if count_items:
                    row["count"] = len(extract_items(value))
                steps.append(row)
                return value
            except Exception as error:
                steps.append({
                    "key": key,
                    "name": name,
                    "status": "failed",
                    "detail": str(getattr(error, "detail", error))[:500],
                })
                return None

        auth = record("auth", "应用鉴权", client.probe)
        if auth is None:
            return {"ok": False, "provider": "changlian", "auth_mode": "test_sign_bridge", "steps": steps}
        categories = record("categories", "算法品目", lambda: flatten_category_tree(client.category_tree()), count_items=True)
        products = record(
            "products",
            "算法产品",
            lambda: _validated_external_items(
                client.products(),
                id_resolver=_product_id,
                error_code="EXTERNAL_PRODUCT_ID_MISSING",
                entity_name="算法产品",
            ),
            count_items=True,
        )
        record(
            "compute_platforms",
            "算力环境",
            lambda: _validated_compute_platforms(client.compute_platforms()),
            count_items=True,
        )
        self._append_algorithm_readonly_diagnostics(
            client=client,
            steps=steps,
            record=record,
            products=products,
            empty_detail="当前没有可用于抽查的算法产品",
        )
        return {
            "ok": all(row.get("status") in {"success", "skipped"} for row in steps),
            "provider": "changlian",
            "auth_mode": "test_sign_bridge",
            "steps": steps,
            "category_sample_available": bool(categories) if isinstance(categories, list) else False,
        }

    def training_preflight(
        self,
        *,
        project_id: str,
        algorithms_path: Path,
        algorithm_id: str,
    ) -> Dict[str, Any]:
        algorithms_path = Path(algorithms_path)
        # The training gate is scoped to a single product. Reading the entire
        # algorithm/version graph here also decodes unrelated evaluation blobs.
        algorithm = open_algorithm_repository(algorithms_path).read_one(str(algorithm_id))
        if algorithm is None:
            raise PlatformError(
                "ALGORITHM_NOT_FOUND",
                "训练算法不存在或已被删除",
                str(algorithm_id),
                "请刷新算法列表后重新选择。",
                404,
            )
        if (
            str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL
            or str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN
        ):
            return {
                "ok": True,
                "ready": True,
                "source": "local",
                "checked_at": utc_now(),
                "algorithm": algorithm,
                "refreshed": False,
            }
        if str(self.repository.config().get("mode") or "local") != "external":
            raise PlatformError(
                "EXTERNAL_PLATFORM_NOT_ACTIVE",
                "当前外部算法平台未启用",
                str(algorithm.get("name") or algorithm_id),
                "请先在“平台对接”启用新畅联并确认连接正常。",
                409,
            )
        product_id = str(algorithm.get("external_product_id") or "").strip()
        if algorithm.get("external_delete_pending") is True:
            raise PlatformError("EXTERNAL_ALGORITHM_CONFIRMED_DELETED", "该算法已确认删除，不能创建新训练",
                                "", "请查看外部算法清理状态。", 409)
        if not product_id:
            raise PlatformError(
                "EXTERNAL_PRODUCT_ID_MISSING",
                "外部算法缺少产品 ID，无法训练",
                str(algorithm.get("name") or algorithm_id),
                "请先重新同步新畅联算法主数据。",
                409,
            )
        client = self._client()
        # The provider client belongs to this request. Bound every successive
        # HTTP hop to the *remaining* budget; a large analysis list must not
        # turn this single-algorithm read into an unbounded training gate.
        deadline = time.monotonic() + EXTERNAL_TRAINING_PREFLIGHT_BUDGET_SECONDS

        def checked_provider_call(call: Callable[[], Any]) -> Any:
            def timeout_error() -> PlatformError:
                return PlatformError(
                    "EXTERNAL_TRAINING_PREFLIGHT_TIMEOUT",
                    "外部算法状态核验超时",
                    f"productId={product_id}",
                    "请重试本算法状态核验；无需重新同步全部算法。",
                    503,
                )

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise timeout_error()
            if isinstance(client, ChangLianClient):
                client.timeout = max(0.05, min(client.timeout, remaining))
            try:
                result = call()
            except Exception as error:
                if time.monotonic() >= deadline:
                    raise timeout_error() from error
                raise
            if time.monotonic() > deadline:
                raise timeout_error()
            return result

        try:
            product_rows = _validated_external_items(
                checked_provider_call(lambda: client.product_info(product_id)),
                id_resolver=_product_id,
                error_code="EXTERNAL_PRODUCT_DETAIL_ID_MISSING",
                entity_name=f"算法产品 {product_id} 详情",
            )
            matches = [dict(row) for row in product_rows if _product_id(row) == product_id]
            if len(matches) != 1:
                raise PlatformError(
                    "EXTERNAL_PRODUCT_DETAIL_ID_MISMATCH",
                    "新畅联算法产品详情身份不一致",
                    f"productId={product_id}; matches={len(matches)}",
                    "请核对产品详情接口返回的 productId 后重试。",
                    502,
                )
            product = matches[0]
            product_status = _value_from(product, "status")
            if product_status is not None and str(product_status).strip() != "1":
                raise PlatformError(
                    "EXTERNAL_ALGORITHM_INACTIVE",
                    "该算法已下架或停用，不能创建训练任务",
                    f"productId={product_id}; status={product_status}",
                    "请先在新畅联恢复算法产品，再重新创建训练任务。",
                    409,
                )
            summaries = _validated_external_items(
                checked_provider_call(lambda: client.analyses(product_id)),
                id_resolver=_analysis_id,
                error_code="EXTERNAL_ANALYSIS_ID_MISSING",
                entity_name=f"算法产品 {product_id} 的分析方式",
            )
            details = [
                checked_provider_call(lambda summary=summary: _analysis_detail_truth(client, summary, product_id=product_id))
                for summary in summaries
            ]
        except PlatformError:
            raise
        except Exception as error:
            raise PlatformError(
                "EXTERNAL_ALGORITHM_REFRESH_FAILED",
                "无法读取该算法的最新新畅联详情",
                str(getattr(error, "detail", error)),
                "该算法可能已被删除，或新畅联当前不可访问。请确认平台连接和算法状态后重试。",
                409,
            ) from error

        visual = _visual_analysis_rows(details)
        if not visual:
            raise PlatformError(
                "EXTERNAL_VISUAL_ANALYSIS_REQUIRED",
                "该算法当前无法进行视觉训练",
                f"productId={product_id}; activeVisualAnalyses=0",
                "该算法当前可能已改为大模型/非视觉分析，或未配置可用视觉分析。只有 status=1 且 analysisType=1 的视觉分析方式可以训练。",
                409,
            )

        remote_summaries = [_analysis_summary(row) for row in details if _analysis_id(row)]
        local_summaries = [
            dict(row) for row in (algorithm.get("external_analyses") or [])
            if isinstance(row, Mapping)
        ]

        def analysis_contract(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, str, str, tuple[str, ...]]]:
            values: list[tuple[str, str, str, tuple[str, ...]]] = []
            for row in rows:
                summary = _analysis_summary(row)
                values.append((
                    str(summary.get("analysis_id") or ""),
                    str(summary.get("analysis_type") or ""),
                    str(summary.get("status") or ""),
                    tuple(sorted(str(value) for value in (summary.get("compute_platform_ids") or []))),
                ))
            return sorted(values)

        remote_name = str(_value_from(product, "productName", "name", "algorithmName") or "").strip()
        remote_code = str(_value_from(product, "productCode", "code") or "").strip()
        remote_category_id = _category_id(product)
        drift_fields = []
        if analysis_contract(local_summaries) != analysis_contract(remote_summaries):
            drift_fields.append("analyses")
        if remote_name and remote_name != str(algorithm.get("name") or "").strip():
            drift_fields.append("name")
        if remote_code != str(algorithm.get("external_product_code") or "").strip():
            drift_fields.append("code")
        if remote_category_id != str(algorithm.get("external_category_id") or "").strip():
            drift_fields.append("category")
        # Names, category/code and changes to unrelated analysis attributes
        # do not revoke the existing visual-training entitlement. In contrast,
        # any previously selectable visual ID which is now missing/disabled or
        # non-visual must fail closed until the canonical sync owner refreshes
        # the mirror. Never mutate the mirror or start global reconciliation
        # during this read-only GET.
        local_visual_ids = {
            _analysis_id(row) for row in local_summaries
            if _analysis_is_visual(row) and _analysis_is_enabled(row)
        }
        remote_visual_ids = {_analysis_id(row) for row in visual}
        selected_id = str(algorithm.get("external_analysis_id") or "").strip()
        revoked_ids = sorted(local_visual_ids - remote_visual_ids)
        if not local_visual_ids or revoked_ids or (selected_id and selected_id not in remote_visual_ids):
            raise PlatformError(
                "EXTERNAL_ALGORITHM_SYNC_REQUIRED",
                "本算法可训练的视觉分析方式已变化，请同步后再训练",
                f"productId={product_id}; revoked_ids={','.join(revoked_ids)}; selected_id={selected_id}",
                "请在“平台对接”同步并确认训练分析方式；预检不会自动同步全部算法。",
                409,
            )

        return {
            "ok": True,
            "ready": True,
            "source": "changlian",
            "checked_at": utc_now(),
            "product_id": product_id,
            "trainable_analysis_ids": [_analysis_id(row) for row in visual],
            "analyses": remote_summaries,
            "algorithm": algorithm,
            "refreshed": False,
            "drift_detected": bool(drift_fields),
            "drift_fields": drift_fields,
        }


    # -- external weight asset evidence ---------------------------------------
    def _weight_cache_scope(self) -> str:
        """Provider-connection identity for the local weight cache.

        Two providers (or two tenants of one provider) may expose the same
        numeric Weight ID. The scope keeps their bytes apart without persisting
        the URL or any credential.
        """
        try:
            config = self.repository.config()
        except Exception:
            config = {}
        base_url = str(config.get("base_url") or "").strip().lower()
        if not base_url:
            return "default"
        digest = hashlib.sha256(f"changlian|{base_url}".encode("utf-8")).hexdigest()[:16]
        return f"conn-{digest}"

    def _download_demand_path(self, project_id: str) -> Path:
        return (
            self.data_dir
            / "external_weight_downloads"
            / "_demands"
            / f"{str(project_id or 'unknown')}.json"
        )

    def read_download_demand(self, project_id: str) -> Dict[str, Any] | None:
        path = self._download_demand_path(project_id)
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def _write_download_demand(self, project_id: str, **patch: Any) -> Dict[str, Any] | None:
        path = self._download_demand_path(project_id)
        current = self.read_download_demand(project_id) or {}
        now = utc_now()
        demand = {
            "schema_version": 2,
            "project_id": str(project_id),
            "created_at": current.get("created_at") or now,
            "revision": int(current.get("revision") or 0),
            "state": str(current.get("state") or "pending"),
            "source": str(current.get("source") or ""),
            "last_task_id": str(current.get("last_task_id") or ""),
            "progress_rounds": int(current.get("progress_rounds") or 0),
            "failure_attempts": int(current.get("failure_attempts") or 0),
            "next_attempt_at": str(current.get("next_attempt_at") or ""),
            "last_result": current.get("last_result") or {},
            "sync_operation_id": str(current.get("sync_operation_id") or ""),
            **patch,
            "updated_at": now,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(path, demand)
        except Exception:
            return None
        return demand

    def clear_download_demand(self, project_id: str) -> None:
        try:
            self._download_demand_path(project_id).unlink()
        except OSError:
            pass

    def note_download_demand(
        self, project_id: str, *, source: str, operation_id: str = "",
    ) -> bool:
        """Persist the intent to fetch missing assets; a new sync reopens old limits.

        The revision identifies this exact request, so a task that finishes later
        cannot clear a demand raised by a newer sync.
        """
        current = self.read_download_demand(project_id) or {}
        revision = int(current.get("revision") or 0) + 1
        written = self._write_download_demand(
            project_id,
            sync_operation_id=str(operation_id or current.get("sync_operation_id") or ""),
            source=str(source or ""),
            state="pending",
            revision=revision,
            progress_rounds=0,
            failure_attempts=0,
            next_attempt_at="",
        )
        return written is not None

    @staticmethod

    def _demand_backoff_seconds(attempts: int) -> int:
        return int(min(3600, 60 * (2 ** max(0, min(int(attempts), 6)))))

    def _active_weight_download_task(self, project_id: str) -> Any | None:
        if self.task_repository_factory is None:
            return None
        from .task_runtime import TaskKind, TaskStatus
        repository = self.task_repository_factory()
        cursor = None
        while True:
            page = repository.list(
                project_id=str(project_id), kinds=[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD],
                statuses=[TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED, TaskStatus.AWAITING_CONFIRMATION],
                limit=50, **({'cursor': cursor} if cursor else {}),
            )
            task = next((item for item in page.items if getattr(item, 'resource_key', '') != 'external.algorithm.migration'), None)
            cursor = getattr(page, 'next_cursor', None)
            if task or not cursor:
                return task

    # -- weight state ----------------------------------------------------------
    def _weight_evidence(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version: Mapping[str, Any],
        weight: Mapping[str, Any],
        model_service: Any,
        storage_configured: bool,
        verify_object: bool = False,
    ) -> Dict[str, Any]:
        """Read-only truth for one Weight: file, digest, artifact identity, OSS.

        A completion claim needs an artifact that actually belongs to this
        project/algorithm/version/target/chip and describes these exact bytes. A
        bare ``storage_status`` string, a same-size replacement or a foreign
        artifact never counts as done.
        """
        classification = classify_external_weight(weight)
        local_path = str(weight.get("local_path") or "").strip()
        local_sha = str(weight.get("local_sha256") or "").strip().lower()
        remote_sha = str(weight.get("file_sha256") or "").strip().lower()
        path = None
        if local_path:
            candidate = Path(local_path).expanduser()
            path = candidate if candidate.is_absolute() else self.data_dir / candidate
        local_exists = bool(path is not None and path.is_file())
        local_size = 0
        local_mtime_ns = 0
        if local_exists:
            try:
                info = path.stat()
                local_size = int(info.st_size)
                local_mtime_ns = int(info.st_mtime_ns)
            except OSError:
                local_exists = False
        # Size/mtime evidence recorded at verification time detects a replaced or
        # corrupted file without re-hashing every model on every heartbeat.
        recorded_size = int(weight.get("local_verified_size") or 0)
        recorded_mtime = int(weight.get("local_verified_mtime_ns") or 0)
        file_unchanged = bool(
            local_exists
            and (
                not recorded_mtime
                or (recorded_mtime == local_mtime_ns and (not recorded_size or recorded_size == local_size))
            )
        )
        artifact: Mapping[str, Any] | None = None
        artifact_id = str(weight.get("artifact_id") or "").strip()
        if artifact_id:
            try:
                artifact = model_service.repository.get(artifact_id)
            except Exception:
                artifact = None
        reused_version_id = str(weight.get("reused_from_version_id") or "").strip()
        artifact_version_ids = {str(version.get("id") or "")}
        if reused_version_id:
            artifact_version_ids.add(reused_version_id)
        artifact_identity_ok = bool(
            artifact
            and str(artifact.get("project_id") or "") == str(project_id)
            and str(artifact.get("algorithm_id") or "") == str(algorithm_id)
            and str(artifact.get("version_id") or "") in artifact_version_ids
            and str(artifact.get("target") or "") == classification["target"]
            and str(artifact.get("chip_code") or "").strip().lower() == classification["chip_code"]
            and str(artifact.get("sha256") or "").strip().lower() == local_sha
            and str(artifact.get("storage_source_id") or "").strip()
            and str(artifact.get("object_key") or "").strip()
        )
        artifact_uploaded = bool(
            artifact_identity_ok
            and str(artifact.get("storage_status") or "").upper() == "UPLOADED"
        )
        if artifact_uploaded and verify_object:
            artifact_uploaded = self._artifact_object_exists(
                model_service, project_id, artifact,
            )
        content_verified = bool(
            local_exists
            and local_sha
            and (not remote_sha or local_sha == remote_sha)
            and (not weight.get("file_size") or local_size == int(weight.get("file_size") or 0))
            and file_unchanged
        )
        qualification_recheck = (
            version.get("qualification_invalidated_reason") in {
                "remote_pt_conflict_resolved", "remote_weight_unobserved",
            }
            and _visible_pt_weight_ids(version.get("external_weights") or []) == [str(weight.get("weight_id") or "")]
            and weight.get("pretrained_recheck_for") != version.get("qualification_invalidated_at")
        )
        if str(weight.get("download_status") or "") == "REMOTE_CHANGED" or qualification_recheck:
            state = WEIGHT_STATE_NEEDS_DOWNLOAD
        elif content_verified:
            if not classification["registrable"]:
                state = WEIGHT_STATE_UNCLASSIFIED
            elif artifact_uploaded:
                state = WEIGHT_STATE_DONE
            elif not storage_configured:
                state = WEIGHT_STATE_STORAGE_UNCONFIGURED
            else:
                state = WEIGHT_STATE_NEEDS_UPLOAD
        elif (
            artifact_uploaded
            and not local_exists
            and (not remote_sha or str(artifact.get("sha256") or "").strip().lower() == remote_sha)
        ):
            # A verified archived object still represents the remote content, so a
            # purged local cache must not trigger another download.
            state = WEIGHT_STATE_LOCAL_MISSING
        elif not classification["auto_download"]:
            state = WEIGHT_STATE_UNCLASSIFIED
        else:
            state = WEIGHT_STATE_NEEDS_DOWNLOAD
        return {
            "algorithm_id": str(algorithm_id),
            "version_id": str(version.get("id") or ""),
            "version_name": str(version.get("version_name") or ""),
            "weight_id": str(weight.get("weight_id") or ""),
            "file_name": str(weight.get("file_name") or ""),
            "state": state,
            "role": classification["role"],
            "artifact_kind": classification["artifact_kind"],
            "target": classification["target"],
            "chip_code": classification["chip_code"],
            "registrable": classification["registrable"],
            "reason": classification["reason"],
            "local_sha256": local_sha,
            "remote_sha256": remote_sha,
            "local_exists": local_exists,
            "local_size": local_size,
            "file_unchanged": file_unchanged,
            "content_verified": content_verified,
            "remote_verified": bool(remote_sha) and bool(local_sha) and local_sha == remote_sha,
            "artifact_id": artifact_id,
            "artifact_identity_ok": artifact_identity_ok,
            "storage_status": str((artifact or {}).get("storage_status") or weight.get("storage_status") or ""),
            "download_status": str(weight.get("download_status") or ""),
            "reused_from_version_id": reused_version_id,
        }

    def weight_download_plan(self, *, project_id: str, algorithm_id: str | None = None, verify_object: bool = False,
                             allowed_algorithm_ids: set[str] | None = None) -> Dict[str, Any]:
        """One read-only classification of every remote Weight of a project."""
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        repository = open_algorithm_repository(algorithms_path)
        model_service = self._model_service()
        try:
            storage_configured = bool(
                str(model_service.repository.config().get("storage_source_id") or "").strip()
            )
        except Exception:
            storage_configured = False
        counts = {
            WEIGHT_STATE_DONE: 0, WEIGHT_STATE_NEEDS_DOWNLOAD: 0,
            WEIGHT_STATE_NEEDS_UPLOAD: 0, WEIGHT_STATE_STORAGE_UNCONFIGURED: 0,
            WEIGHT_STATE_UNCLASSIFIED: 0, WEIGHT_STATE_LOCAL_MISSING: 0,
        }
        items: list[Dict[str, Any]] = []
        skipped_versions: list[Dict[str, str]] = []
        skipped_weights: list[Dict[str, str]] = []
        for algorithm in repository.read_all():
            current_algorithm = str(algorithm.get("id") or "")
            if algorithm_id and current_algorithm != str(algorithm_id):
                continue
            if allowed_algorithm_ids is not None and current_algorithm not in allowed_algorithm_ids:
                continue
            for version in algorithm.get("versions") or []:
                if not isinstance(version, Mapping):
                    continue
                if not _weight_remote_observed(version):
                    if version.get("external_weights"):
                        skipped_versions.append({
                            "version_id": str(version.get("id") or ""),
                            "reason": "REMOTE_SNAPSHOT_NOT_OBSERVED",
                        })
                    continue
                for weight in version.get("external_weights") or []:
                    if not isinstance(weight, Mapping):
                        continue
                    if str(weight.get("remote_visibility") or "").upper() == "UNOBSERVED":
                        # The Weight was not part of the latest remote snapshot;
                        # a merged local remnant must never be auto-downloaded.
                        skipped_weights.append({
                            "version_id": str(version.get("id") or ""),
                            "weight_id": str(weight.get("weight_id") or ""),
                            "reason": "REMOTE_WEIGHT_NOT_OBSERVED",
                        })
                        continue
                    entry = self._weight_evidence(
                        project_id=project_id,
                        algorithm_id=current_algorithm,
                        version=version,
                        weight=weight,
                        model_service=model_service,
                        storage_configured=storage_configured,
                        verify_object=verify_object,
                    )
                    counts[entry["state"]] = counts.get(entry["state"], 0) + 1
                    items.append(entry)
        needs = [item for item in items if item["state"] in WEIGHT_STATE_NEEDS]
        needs.sort(key=lambda item: 0 if item["state"] == WEIGHT_STATE_NEEDS_DOWNLOAD else 1)
        return {
            "ok": True,
            "project_id": str(project_id),
            "storage_configured": storage_configured,
            "cache_scope": self._weight_cache_scope(),
            "counts": counts,
            "items": items,
            "needs": needs,
            "skipped_versions": skipped_versions,
            "skipped_weights": skipped_weights,
        }

    def migration_products(self) -> Dict[str, Any]:
        self._assert_sync_active()
        client = self._client()
        products = _migration_complete_rows(client.products(status=''), _product_id, '算法产品')
        return {'connection': {'provider': '新畅联', 'base_url': str(getattr(client,'base_url','') or self.repository.config().get('base_url') or ''),
                               'fingerprint': _connection_fingerprint(client)},
                'items': [{'product_id': _product_id(row),
                           'name': str(_value_from(row, 'productName', 'name') or _product_id(row))} for row in products]}

    def _migration_snapshot(self, client, product_ids, *, cancelled=lambda: False):
        products = _migration_complete_rows(client.products(status=''), _product_id, '算法产品')
        requested = set(product_ids)
        selected = {str(_product_id(row)): row for row in products if str(_product_id(row)) in requested}
        versions, weights = {}, {}
        total_weights = 0
        for product_id in sorted(selected):
            if cancelled():
                raise InterruptedError('external migration cancelled')
            version_rows = _migration_complete_rows(client.version_list_by_product(product_id),
                lambda row: str(_value_from(row, 'algoVersionId', 'id') or ''), f'产品 {product_id} 版本')
            versions[product_id] = version_rows
            if sum(map(len, versions.values())) > 1000:
                raise PlatformError('MIGRATION_SCOPE_LIMIT', '所选版本超出预检上限', '', '请分批选择产品。', 422)
            for row in version_rows:
                if cancelled():
                    raise InterruptedError('external migration cancelled')
                version_id = str(_value_from(row, 'algoVersionId', 'id'))
                bound = str(_value_from(row, 'productId') or '')
                if (bound and bound != product_id) or version_id in weights:
                    raise PlatformError('MIGRATION_REMOTE_ID_CONFLICT', '远端版本归属不唯一', '', '请核对产品及版本身份。', 409)
                rows = _migration_complete_rows(client.weight_list_by_version(version_id),
                    lambda item: str(_value_from(item, 'weightId', 'id') or ''), f'版本 {version_id} 权重')
                if any(str(_value_from(item, 'algoVersionId', 'versionId') or version_id) != version_id for item in rows):
                    raise PlatformError('MIGRATION_REMOTE_ID_CONFLICT', '远端权重归属不一致', '', '请核对版本和 Weight 身份。', 409)
                weights[version_id] = rows
                total_weights += len(rows)
                if total_weights > 5000:
                    raise PlatformError('MIGRATION_SCOPE_LIMIT', '所选权重超出预检上限', '', '请分批选择产品。', 422)
        evidence = {'provider': _connection_fingerprint(client), 'missing': sorted(requested - selected.keys()),
                    'products': {key: selected[key] for key in sorted(selected)},
                    'versions': {key: sorted(rows,key=lambda row: str(_value_from(row,'algoVersionId','id'))) for key,rows in versions.items()},
                    'weights': {key: sorted(rows,key=lambda row: str(_value_from(row,'weightId','id'))) for key,rows in weights.items()}}
        revision = hashlib.sha256(json.dumps(evidence, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        return {'revision': revision, **evidence}

    def migration_preflight(self, *, project_id: str, algorithms_path: Path, product_ids, client=None) -> Dict[str, Any]:
        self._assert_sync_active()
        client = client or self._client()
        snapshot = self._migration_snapshot(client, product_ids)
        repository = open_algorithm_repository(algorithms_path)
        active = {str(row.get('id')): row for row in repository.read_all()}
        counts = dict(algorithms_new=0, algorithms_existing=0, versions_new=0, versions_existing=0,
                      weights_to_download=0, weights_reusable=0, content_changed=0, conflicts=0,
                      unknown=0, remote_missing=len(snapshot['missing']), retired_versions=0)
        rows = []
        for product_id, product in snapshot['products'].items():
            algorithm_id = _stable_external_id(PROVIDER_CHANGLIAN, product_id)
            existing = active.get(algorithm_id)
            local_fingerprint = str((existing or {}).get('external_connection_fingerprint') or '')
            if existing and (existing.get('external_product_id') != product_id or
                             (local_fingerprint and local_fingerprint != snapshot['provider'])):
                counts['conflicts'] += 1
                rows.append({'product_id': product_id, 'algorithm_id': algorithm_id, 'state': 'IDENTITY_CONFLICT'})
                continue
            counts['algorithms_existing' if existing else 'algorithms_new'] += 1
            known_versions = {str(row.get('external_version_id')): row for row in (existing or {}).get('versions', [])}
            for version in snapshot['versions'][product_id]:
                remote_id = str(_value_from(version, 'algoVersionId', 'id'))
                local = known_versions.get(remote_id)
                version_id = str(local['id']) if local else _stable_external_id(PROVIDER_CHANGLIAN, f'version:{remote_id}')
                try:
                    repository.refuse_retired_version_mutation(algorithm_id, version_id)
                except PlatformError as error:
                    if error.code not in {'ALGORITHM_VERSION_RETIRED','RETIREMENT_IN_PROGRESS'}:
                        raise
                    counts['retired_versions'] += 1
                    continue
                counts['versions_existing' if local else 'versions_new'] += 1
                stored = {str(row['weight_id']): row for row in (local or {}).get('external_weights', []) if row.get('weight_id')}
                for raw in snapshot['weights'][remote_id]:
                    weight_id = str(_value_from(raw, 'weightId', 'id'))
                    remote_sha = str(_value_from(raw,'fileSha256') or '').strip().lower()
                    weight = stored.get(weight_id) or {}
                    old_sha = str(weight.get('file_sha256') or '').strip().lower()
                    download_path = str(_value_from(raw,'filePath') or '')
                    if remote_sha and old_sha and remote_sha != old_sha:
                        counts['content_changed'] += 1
                    if not download_path or not re.fullmatch(r'[0-9a-f]{64}', remote_sha):
                        counts['unknown'] += 1
                    elif weight and weight.get('local_verified_mtime_ns') and self._weight_evidence(
                        project_id=project_id, algorithm_id=algorithm_id, version=local,
                        weight={**weight, 'file_sha256':remote_sha}, model_service=self._model_service(),
                        storage_configured=False, verify_object=False,
                    ).get('content_verified'):
                        counts['weights_reusable'] += 1
                    else:
                        counts['weights_to_download'] += 1
            rows.append({'product_id':product_id, 'algorithm_id':algorithm_id,
                         'name':str(_value_from(product,'productName','name') or product_id),
                         'state':'EXISTING' if existing else 'NEW'})
        rows.extend({'product_id':pid,'state':'REMOTE_MISSING'} for pid in snapshot['missing'])
        return {'project_id':project_id, 'revision':snapshot['revision'], 'connection_fingerprint':snapshot['provider'],
                'task_id':self._migration_task_id(project_id, product_ids, snapshot['revision']),
                'counts':counts, 'items':rows, 'can_start':not counts['conflicts'] and not counts['remote_missing'] and bool(rows)}

    @staticmethod
    def _migration_task_id(project_id, product_ids, revision):
        identity = hashlib.sha256(json.dumps([project_id, sorted(set(product_ids)), revision], separators=(',', ':')).encode())
        return f'extmigration_{identity.hexdigest()[:40]}'

    def _migration_runtime(self):
        if self.task_repository_factory is None or self.task_artifacts_factory is None:
            raise PlatformError('MIGRATION_RUNTIME_UNAVAILABLE', '迁移任务运行时不可用', '', '请检查中心 Worker。', 503)
        return self.task_repository_factory(), self.task_artifacts_factory()

    def enqueue_migration(self, project_id: str, product_ids, revision: str):
        self._assert_sync_active()
        from .task_runtime import TaskKind, TaskRecord

        ids = sorted(set(product_ids))
        task_id = self._migration_task_id(project_id, ids, revision)
        repository, artifacts = self._migration_runtime()
        try:
            with FileLock(str(artifacts.artifact_path(task_id, 'admission.lock')), timeout=0):
                existing = repository.get(task_id)
                if existing:
                    return self.migration_status(project_id, task_id)
                if repository.is_deleted(task_id):
                    raise PlatformError('MIGRATION_TASK_RETIRED', '原迁移任务已退役', '', '请重新核对迁移范围。', 409)
                artifacts.atomic_write_json(task_id, 'request.json', {
                    'operation': 'external_migration', 'project_id': project_id, 'product_ids': ids, 'revision': revision,
                })
                repository.create(TaskRecord.new(task_id, project_id, TaskKind.EXTERNAL_WEIGHT_DOWNLOAD,
                                  'request.json', 'external.algorithm.migration', required_capabilities=('external.weight.download',)),
                                  artifacts=artifacts)
        except Timeout as error:
            raise PlatformError('MIGRATION_ADMISSION_BUSY', '迁移正在受理', '', '请核对原任务。', 409) from error
        return self.migration_status(project_id, task_id)

    def migration_status(self, project_id: str, task_id: str, *, action: str = ''):
        from .task_runtime import TaskKind, TaskStatus

        repository, artifacts = self._migration_runtime()
        task = repository.get(task_id)
        if (not task or task.project_id != project_id or task.kind is not TaskKind.EXTERNAL_WEIGHT_DOWNLOAD
                or task.resource_key != 'external.algorithm.migration'):
            raise PlatformError('MIGRATION_TASK_NOT_FOUND', '迁移任务不存在', '', '', 404)
        payload = artifacts.read_json(task_id, task.payload_ref, default={})
        if action == 'cancel':
            task = repository.request_cancel(task_id)
        elif action == 'retry' and task.status in {TaskStatus.FAILED, TaskStatus.PARTIAL_SUCCESS, TaskStatus.CANCELLED}:
            task = repository.retry(task_id)
        return {'task_id':task.task_id, 'project_id':task.project_id, 'product_ids':payload.get('product_ids') or [],
                'status':task.status.value, 'stage':task.stage, 'progress':task.progress, 'current_item':task.current_item,
                'metrics':artifacts.read_json(task_id, 'progress.json', default={}),
                'error':task.error, 'result':artifacts.read_json(task_id, task.result_ref, default={}) if task.result_ref else None}

    def execute_migration(self, project_id, product_ids, revision, *, on_progress, should_cancel):
        client = self._client()
        on_progress({'stage':'checking_plan'})
        snapshot = self._migration_snapshot(client, product_ids, cancelled=should_cancel)
        if snapshot['revision'] != revision or snapshot['missing']:
            raise PlatformError('MIGRATION_PLAN_STALE', '远端范围已变化或缺失', '', '请重新运行迁移预检。', 409)
        path = self.data_dir / 'projects' / project_id / 'algorithms.json'
        on_progress({'stage':'syncing_metadata'})
        metadata = self.sync(project_id=project_id, algorithms_path=path, migration_snapshot=snapshot,
                             should_cancel=should_cancel)
        on_progress({'stage':'metadata_synced','versions':metadata['sync']['counts'].get('versions_imported', 0)})
        allowed = {_stable_external_id(PROVIDER_CHANGLIAN, product_id) for product_id in snapshot['products']}
        downloads = {'downloaded':0, 'storage_uploaded':0, 'failed':0}
        previous_remaining = None
        for _ in range(51):
            if should_cancel():
                raise InterruptedError('external migration cancelled')
            part = self.download_pending_weights(project_id=project_id, limit=100, on_progress=on_progress,
                                                 should_cancel=should_cancel, allowed_algorithm_ids=allowed)
            for key in ('downloaded','storage_uploaded','failed'):
                downloads[key] += int(part.get(key) or 0)
            remaining = int(part.get('remaining') or 0)
            if not remaining or remaining == previous_remaining:
                break
            previous_remaining = remaining
        downloads.update({key: int(part.get(key) or 0) for key in ('remaining','unclassified','storage_unconfigured','local_missing','storage_failed','done','skipped')})
        counts = metadata['sync']['counts']
        partial = (metadata['sync']['status'] == 'partial' or counts.get('master_data_pending') or counts.get('connection_conflicts')
                   or any(downloads[key] for key in ('failed','remaining','unclassified','storage_failed','storage_unconfigured','local_missing')))
        return {'project_id':project_id, 'product_ids':sorted(snapshot['products']), 'revision':revision,
                'metadata':counts, 'weights':downloads, 'partial':bool(partial)}

    def _reusable_local_weight_asset(
        self,
        *,
        project_id: str,
        version: Mapping[str, Any],
        weight: Mapping[str, Any],
    ) -> Dict[str, Any] | None:
        """Reuse this platform's own model for a Weight it published earlier.

        The link is proven by the publication mapping (external version -> local
        version) plus a canonical ModelArtifact with the same digest, target and
        chip. A file name or a bare digest shared across algorithms is never
        enough to claim business ownership.
        """
        external_version_id = str(version.get("external_version_id") or "").strip()
        digest = str(weight.get("file_sha256") or "").strip().lower()
        if not external_version_id or not digest:
            return None
        try:
            published = _published_local_versions(
                self.data_dir, PROVIDER_CHANGLIAN, project_id,
            )
        except Exception:
            return None
        algorithm_id, _, version_id = str(published.get(external_version_id) or "").partition("::")
        if not algorithm_id or not version_id:
            return None
        classification = classify_external_weight(weight)
        if not classification["registrable"]:
            return None
        try:
            rows = self._model_service().repository.list(
                project_id=str(project_id), algorithm_id=algorithm_id,
                version_id=version_id, limit=100,
            )
        except Exception:
            return None
        for row in rows:
            if str(row.get("sha256") or "").strip().lower() != digest:
                continue
            if str(row.get("target") or "") != classification["target"]:
                continue
            if str(row.get("chip_code") or "").strip().lower() != classification["chip_code"]:
                continue
            if str(row.get("storage_status") or "").upper() != "UPLOADED":
                continue
            if not str(row.get("object_key") or "").strip():
                continue
            return {
                "algorithm_id": algorithm_id,
                "version_id": version_id,
                "artifact": dict(row),
            }
        return None

    @staticmethod
    def _artifact_object_exists(model_service: Any, project_id: str, artifact: Mapping[str, Any]) -> bool:
        """Reuse the storage-provider owner to check one archived object."""
        try:
            provider = model_service._provider(
                str(project_id), str(artifact.get("storage_source_id") or ""),
            )
            return bool(provider.exists(str(artifact.get("object_key") or "")))
        except Exception:
            return False

    def _weight_artifact_metadata(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        weight: Mapping[str, Any],
        version: Mapping[str, Any],
        classification: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> Dict[str, Any]:
        return {
            "downloaded_from": "changlian_external_weight",
            "external_weight_id": str(weight.get("weight_id") or ""),
            "external_product_id": str(version.get("external_product_id") or ""),
            "external_version_id": str(version.get("external_version_id") or ""),
            "external_file_sha256": str(weight.get("file_sha256") or ""),
            "external_file_name": str(weight.get("file_name") or ""),
            "external_created_at": str(weight.get("external_created_at") or ""),
            "external_updated_at": str(weight.get("external_updated_at") or ""),
            "weight_role": classification["role"],
            "weight_target": classification["target"],
            "weight_chip_code": classification["chip_code"],
            "remote_sha256_verified": bool(result.get("remote_sha256_verified")),
            "cache_scope": str(result.get("cache_scope") or ""),
            "content_key": str(result.get("content_key") or ""),
            "cache_origin": str(result.get("cache_origin") or ""),
            "imported_at": utc_now(),
        }

    def _register_weight_artifact(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        version: Mapping[str, Any],
        weight: Mapping[str, Any],
        classification: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Register (or re-register) one Weight as a canonical ModelArtifact."""
        return self._model_service().ensure_uploaded({
            "artifact_id": "ext_" + uuid.uuid4().hex,
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "version_id": str(version_id),
            "artifact_kind": classification["artifact_kind"],
            "target": classification["target"],
            "chip_code": classification["chip_code"],
            "file_name": str(weight.get("file_name") or Path(result["path"]).name),
            "source_path": result["path"],
            "sha256": result["sha256"],
            "size_bytes": result["size_bytes"],
            "metadata": self._weight_artifact_metadata(
                project_id=project_id, algorithm_id=algorithm_id,
                weight=weight, version=version,
                classification=classification, result=result,
            ),
        })

    def _will_be_superseded(self, project_id: str, algorithm_id: str, version_id: str,
                            weight: Mapping[str, Any]) -> bool:
        """Avoid archiving a transfer already superseded by sync."""
        path = self.data_dir / "projects" / project_id / "algorithms.json"
        algorithm = open_algorithm_repository(path).read_one(algorithm_id) or {}
        version = next((row for row in algorithm.get("versions") or [] if row.get("id") == version_id), {})
        live = next((row for row in version.get("external_weights") or []
                     if row.get("weight_id") == weight.get("weight_id")), {})
        digest = str(weight.get("file_sha256") or "")
        return (
            not live or live.get("remote_visibility") == "UNOBSERVED"
            or str(live.get("file_sha256") or "") != digest
            or int(live.get("file_size") or 0) != int(weight.get("file_size") or 0)
            or (not digest and live.get("file_path") != weight.get("file_path"))
        )

    def _converge_pretrained_ready(
        self,
        *,
        version: Mapping[str, Any],
        weight: Mapping[str, Any],
        uploaded: bool,
        remote_verified: bool,
    ) -> Dict[str, Any]:
        """Recompute training readiness from stored security evidence, not from OSS alone."""
        security = str(weight.get("pretrained_security_status") or "").upper()
        verified = bool(
            security == "VERIFIED"
            and weight.get("pretrained_eligible") is True
            and remote_verified
            and uploaded
            and str(version.get("pretrained_source_weight_id") or "").strip()
            in {"", str(weight.get("weight_id") or "")}
        )
        patch: Dict[str, Any] = {
            "pretrained_ready": verified,
            "pretrained_security_status": security or str(weight.get("pretrained_security_status") or ""),
        }
        if uploaded and weight.get("pretrained_eligible") is True and not verified:
            patch["pretrained_inspection_error"] = str(
                weight.get("pretrained_security_detail")
                or weight.get("pretrained_inspection_error")
                or "PT 未通过安全验证或远端摘要校验"
            )[:500]
        return patch

    @staticmethod
    def _demand_identity(demand: Mapping[str, Any]) -> tuple[str, int]:
        return str(demand.get("last_task_id") or ""), int(demand.get("revision") or 0)

    def _project_ids(self) -> list[str]:
        path = self.data_dir / "projects.json"
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(rows, list):
            return []
        result = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            project_id = str(row.get("id") or "").strip()
            if project_id and (self.data_dir / "projects" / project_id / "meta.json").is_file():
                result.append(project_id)
        return result

    def _sync_consumed_path(self, project_id: str) -> Path:
        return (
            self.data_dir / "external_weight_downloads" / "_sync_consumed"
            / f"{str(project_id or 'unknown')}.json"
        )

    def _read_sync_consumed(self, project_id: str) -> str:
        try:
            value = json.loads(self._sync_consumed_path(project_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str((value or {}).get("operation_id") or "") if isinstance(value, Mapping) else ""

    def _mark_sync_consumed(self, project_id: str, operation_id: str) -> None:
        path = self._sync_consumed_path(project_id)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(path, {"operation_id": str(operation_id), "consumed_at": utc_now()})
        except Exception:
            pass

    def _recover_demands_from_sync_receipts(self, now: datetime) -> int:
        """Compensate a committed sync whose demand write never happened.

        Consumption is tracked by the persisted sync operation id rather than by a
        time window, so a long service outage cannot lose the intent: the pending
        receipt stays different from the consumed watermark and is recovered on the
        next heartbeat, however late that is.
        """
        recovered = 0
        for project_id in self._project_ids():
            try:
                operation = self.repository.sync_operation(project_id)
            except Exception:
                continue
            if not isinstance(operation, Mapping):
                continue
            if operation.get('migration_scope'):
                continue
            if str(operation.get("status") or "") not in {"success", "partial"}:
                continue
            operation_id = str(operation.get("operation_id") or operation.get("id") or "")
            if not operation_id or self._read_sync_consumed(project_id) == operation_id:
                continue
            demand = self.read_download_demand(project_id)
            if demand is not None:
                # An existing demand only covers this receipt when it proves it.
                if str(demand.get("sync_operation_id") or "") == operation_id:
                    self._mark_sync_consumed(project_id, operation_id)
                elif self.note_download_demand(
                    project_id, source="sync_receipt_recovery", operation_id=operation_id,
                ):
                    self._mark_sync_consumed(project_id, operation_id)
                continue
            try:
                plan = self.weight_download_plan(project_id=project_id)
            except Exception:
                continue
            if not plan["needs"]:
                self._mark_sync_consumed(project_id, operation_id)
                continue
            if self.note_download_demand(
                project_id, source="sync_receipt_recovery", operation_id=operation_id,
            ):
                recovered += 1
                self._mark_sync_consumed(project_id, operation_id)
            # Persisting the intent failed: the watermark must not advance, so the
            # next heartbeat retries instead of silently losing the requirement.
        return recovered

    def _patch_weight_record(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        weight_id: str,
        weight_fields: Mapping[str, Any],
        version_patch: Mapping[str, Any] | None = None,
        expect_remote_sha: str | None = None,
        expect_remote_size: int | None = None,
        expect_remote_path: str | None = None,
        superseded_only: bool = False,
    ) -> Dict[str, Any]:
        """Merge one Weight record under the existing cross-process version fence.

        When the caller froze a remote identity before the download, the current
        snapshot is compared inside the fence: a newer remote version must never
        be overwritten by the finished older transfer.
        """
        from .model_artifacts import model_delivery_version_fence
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        with model_delivery_version_fence(self.data_dir, project_id, algorithm_id, version_id):
            repository = open_algorithm_repository(algorithms_path)
            algorithm = repository.read_one(str(algorithm_id))
            if not isinstance(algorithm, dict):
                raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
            version = next(
                (row for row in algorithm.get("versions") or []
                 if isinstance(row, Mapping) and str(row.get("id") or "") == str(version_id)),
                None,
            )
            if version is None:
                raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", str(version_id), "请刷新版本列表。", 404)
            weights = [dict(row) for row in version.get("external_weights") or [] if isinstance(row, Mapping)]
            position = next(
                (index for index, row in enumerate(weights)
                 if str(row.get("weight_id") or "") == str(weight_id)),
                None,
            )
            if position is None:
                raise PlatformError("EXTERNAL_WEIGHT_NOT_FOUND", "外部权重不存在", str(weight_id), "请重新同步历史版本。", 404)
            current = weights[position]
            if expect_remote_sha is not None:
                current_sha = str(current.get("file_sha256") or "").strip().lower()
                current_size = int(current.get("file_size") or 0)
                if str(current.get("remote_visibility") or "").upper() == "UNOBSERVED" or current_sha != str(expect_remote_sha or "").strip().lower() or (
                    expect_remote_size is not None and current_size != int(expect_remote_size)
                ) or (not current_sha and expect_remote_path is not None
                      and str(current.get("file_path") or "") != expect_remote_path):
                    superseded = {
                        "superseded_local_sha256": str(weight_fields.get("local_sha256") or ""),
                        "superseded_local_path": str(weight_fields.get("local_path") or ""),
                        "remote_changed_at": utc_now(),
                    }
                    weights[position] = {**current, **superseded}
                    patch: Dict[str, Any] = {"external_weights": weights}
                    repository.patch_version(str(algorithm_id), str(version_id), patch, now=utc_now())
                    return {"weight": weights[position], "version_patch": patch, "superseded": True}
            if superseded_only:
                return {"weight": current, "version_patch": {}, "superseded": False}
            weights[position] = {**current, **dict(weight_fields)}
            qualification = dict(version_patch or {})
            if qualification:
                pt_ids = _visible_pt_weight_ids(weights)
                if len(pt_ids) > 1:
                    qualification = _version_qualification_invalidation(version, weights)
                elif pt_ids == [str(weight_id)]:
                    qualification["pretrained_source_conflict"] = []
                    if qualification.get("pretrained_ready") is True:
                        qualification.update(qualification_invalidated_reason="", qualification_recoverable=False)
            patch = {"external_weights": weights, **qualification}
            repository.patch_version(str(algorithm_id), str(version_id), patch, now=utc_now())
            return {"weight": weights[position], "version_patch": patch, "superseded": False}

    @staticmethod
    def _pt_security_evidence(path: Path, *, release_name: str = "") -> Dict[str, Any]:
        """Trusted-official bytes or a real OS-sandbox probe; nothing else.

        Both accepted sources already return the class list, task and framework,
        so the caller never needs a second, unsandboxed checkpoint load. Absence
        of a sandbox is an explicit stop, never a fallback.
        """
        from .mother_model_assets import (
            verify_checkpoint_in_sandbox,
            verify_trusted_official_checkpoint,
        )

        def evidence(names, task, framework, source, detail, status):
            labels = [
                {"class_id": index, "code": str(name)}
                for index, name in enumerate(list(names or []))
                if str(name or "").strip()
            ]
            return {
                "status": str(status or "UNKNOWN"),
                "source": source,
                "detail": str(detail or "")[:300],
                "trainable": str(status or "") == "VERIFIED",
                "labels": labels,
                "class_count": len(labels),
                "task": str(task or ""),
                "framework": str(framework or ""),
            }

        trusted_error = ""
        try:
            trusted = verify_trusted_official_checkpoint(path, release_name=release_name)
        except Exception as error:
            trusted = None
            trusted_error = f"{type(error).__name__}: {error}"
        if isinstance(trusted, Mapping) and str(trusted.get("validation_status")) == "VERIFIED":
            return evidence(
                trusted.get("names"), trusted.get("task"), trusted.get("framework"),
                "trusted_official", "", "VERIFIED",
            )
        try:
            probe = verify_checkpoint_in_sandbox(path) or {}
        except Exception as error:
            return evidence(
                (), "", "", "sandbox",
                f"{type(error).__name__}: {error}", "SANDBOX_UNAVAILABLE",
            )
        status = str(probe.get("validation_status") or "UNKNOWN").upper()
        if status != "VERIFIED" or probe.get("trainable") is not True:
            return evidence(
                (), probe.get("task"), probe.get("framework"), "sandbox",
                probe.get("validation_error") or trusted_error, status,
            )
        return evidence(
            probe.get("names"), probe.get("task"), probe.get("framework"), "sandbox",
            probe.get("architecture"), "VERIFIED",
        )

    def retry_weight_storage(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        weight_id: str,
    ) -> Dict[str, Any]:
        """Retry only the registration/OSS half of an already verified local file."""
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        repository = open_algorithm_repository(algorithms_path)
        algorithm = repository.read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        version = next(
            (row for row in algorithm.get("versions") or []
             if isinstance(row, Mapping) and str(row.get("id") or "") == str(version_id)),
            None,
        )
        if version is None:
            raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", str(version_id), "请刷新版本列表。", 404)
        weight = next(
            (dict(row) for row in version.get("external_weights") or []
             if isinstance(row, Mapping) and str(row.get("weight_id") or "") == str(weight_id)),
            None,
        )
        if weight is None:
            raise PlatformError("EXTERNAL_WEIGHT_NOT_FOUND", "外部权重不存在", str(weight_id), "请重新同步历史版本。", 404)
        model_service = self._model_service()
        classification = classify_external_weight(weight)
        local_path = str(weight.get("local_path") or "").strip()
        local_file = None
        if local_path:
            candidate = Path(local_path).expanduser()
            local_file = candidate if candidate.is_absolute() else self.data_dir / candidate
        local_sha = str(weight.get("local_sha256") or "").strip().lower()
        remote_sha = str(weight.get("file_sha256") or "").strip().lower()
        artifact_id = str(weight.get("artifact_id") or "").strip()
        if local_file is None or not local_file.is_file():
            row = None
            if artifact_id:
                try:
                    row = model_service.repository.get(artifact_id)
                except Exception:
                    row = None
            if row is not None and str(row.get("storage_status") or "").upper() == "UPLOADED":
                return {"ok": True, "reason": "OSS_OBJECT_ALREADY_ARCHIVED", "weight_id": str(weight_id)}
            return {"ok": False, "reason": "LOCAL_FILE_MISSING", "weight_id": str(weight_id)}
        try:
            actual_sha, actual_size = _sha256_file(local_file)
        except OSError:
            return {"ok": False, "reason": "LOCAL_FILE_MISSING", "weight_id": str(weight_id)}
        if not local_sha or actual_sha != local_sha or (remote_sha and local_sha != remote_sha) or (
            weight.get("file_size") and actual_size != int(weight["file_size"])
        ):
            return {"ok": False, "reason": "LOCAL_CONTENT_NOT_REMOTE_VERIFIED", "weight_id": str(weight_id)}
        if not classification["registrable"]:
            return {"ok": False, "reason": classification["reason"] or "ROLE_NOT_REGISTRABLE", "weight_id": str(weight_id)}
        result = {
            "path": str(local_file), "sha256": local_sha,
            "size_bytes": actual_size,
            "remote_sha256_verified": bool(remote_sha and local_sha == remote_sha),
            "cache_scope": str(weight.get("cache_scope") or ""),
            "content_key": str(weight.get("content_key") or ""),
            "cache_origin": str(weight.get("cache_origin") or ""),
        }
        artifact = None
        try:
            if artifact_id:
                artifact = model_service.retry(artifact_id)
            else:
                # The local file is already trusted, so a missing registration is
                # repaired instead of being reported as unrecoverable.
                artifact = self._register_weight_artifact(
                    project_id=project_id, algorithm_id=algorithm_id,
                    version_id=version_id, version=version, weight=weight,
                    classification=classification, result=result,
                )
        except Exception as error:
            self._patch_weight_record(
                project_id=project_id, algorithm_id=algorithm_id,
                version_id=version_id, weight_id=weight_id,
                weight_fields={"storage_status": "FAILED", "storage_error": str(error)[:500]},
                expect_remote_sha=str(weight.get("file_sha256") or "").strip().lower(),
                expect_remote_size=int(weight.get("file_size") or 0),
                expect_remote_path=str(weight.get("file_path") or ""),
            )
            return {"ok": False, "reason": "STORAGE_RETRY_FAILED", "error": str(error)[:300], "weight_id": str(weight_id)}
        status = str(artifact.get("storage_status") or "")
        uploaded = status.upper() == "UPLOADED"
        version_patch: Dict[str, Any] = {}
        if classification["role"] == WEIGHT_ROLE_PT:
            version_patch = self._converge_pretrained_ready(
                version=version, weight=weight, uploaded=uploaded,
                remote_verified=bool(result["remote_sha256_verified"]),
            )
        # Revoke an older public licence before committing the business PT row.
        # If revocation fails, no new external identity is created.
        self._invalidate_public_identity(version_patch)
        patched = self._patch_weight_record(
            project_id=project_id, algorithm_id=algorithm_id,
            version_id=version_id, weight_id=weight_id,
            weight_fields={
                "storage_status": status,
                "storage_error": str(artifact.get("storage_error") or "")[:500],
                "artifact_uploaded": uploaded,
                "artifact_id": str(artifact.get("artifact_id") or artifact_id),
                "asset_status": "" if uploaded else "STORAGE_FAILED",
                "asset_status_reason": "" if uploaded else str(artifact.get("storage_error") or "OSS_NOT_ARCHIVED")[:300],
            },
            version_patch=version_patch,
            expect_remote_sha=str(weight.get("file_sha256") or "").strip().lower(),
            expect_remote_size=int(weight.get("file_size") or 0),
        )
        if patched.get("superseded"):
            return {"ok": False, "reason": "SUPERSEDED_BY_REMOTE_CHANGE", "weight_id": str(weight_id)}
        return {
            "ok": uploaded, "reason": "STORAGE_RETRIED", "storage_status": status,
            "weight_id": str(weight_id), "version": {
                key: value for key, value in patched["version_patch"].items()
                if key != "external_weights"
            },
        }


    def _invalidate_public_identity(self, version_patch: Mapping[str, Any] | None) -> None:
        """An external business PT identity revokes an older public licence."""
        sha = str((version_patch or {}).get("pretrained_sha256") or "").strip().lower()
        if not sha:
            return
        from .mother_model_assets import invalidate_public_mother_model_identity

        try:
            invalidate_public_mother_model_identity(self.data_dir, sha)
        except Exception as error:
            logging.getLogger(__name__).exception(
                "Could not invalidate a public mother-model identity before an external PT commit")
            raise HTTPException(
                status_code=409,
                detail="PUBLIC_IDENTITY_REVOCATION_FAILED：无法撤销同一权重的旧公共资格，已拒绝提交外部业务 PT；请修复母模型登记存储后重试。",
            ) from error

    @staticmethod
    def _weight_key(entry: Mapping[str, Any]) -> str:
        return f"{entry.get('algorithm_id')}::{entry.get('version_id')}::{entry.get('weight_id')}"


    @staticmethod
    def _weight_lane_turn(checkpoint_path: Path) -> int:
        try:
            document = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        if not isinstance(document, Mapping):
            return 0
        try:
            return int(document.get("lane_turn") or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _weight_failure_counts(checkpoint_path: Path, project_id: str) -> Dict[str, int]:
        """Persisted per-content failure memory, used only to order retries.

        The map is never rewritten from scratch, so failures accumulate across
        batches; a new content identity starts at zero because the digest is part
        of the key.
        """
        try:
            document = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(document, Mapping):
            return {}
        raw = document.get("failures")
        counts: Dict[str, int] = {}
        if isinstance(raw, Mapping):
            for key, value in raw.items():
                try:
                    counts[str(key)] = int(value or 0)
                except (TypeError, ValueError):
                    continue
        return counts

    def _weight_identity(self, entry: Mapping[str, Any]) -> str:
        """Connection + algorithm + version + weight + content digest."""
        return "|".join((
            self._weight_cache_scope(),
            str(entry.get("algorithm_id") or ""),
            str(entry.get("version_id") or ""),
            str(entry.get("weight_id") or ""),
            str(entry.get("remote_sha256") or entry.get("local_sha256") or ""),
        ))

    def download_pending_weights(
        self,
        *,
        project_id: str,
        limit: int = 20,
        allow_private: bool = False,
        on_progress: Callable[[Dict[str, Any]], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        allowed_algorithm_ids: set[str] | None = None,
    ) -> Dict[str, Any]:
        """Fetch and archive every missing Weight of one project, in bounded batches.

        The plan is derived from live evidence (file + digest + ModelArtifact +
        OSS row), never from a previous checkpoint, so a changed remote digest or
        a stale checkpoint can never suppress a required download.
        """
        scope = ('-' + hashlib.sha256(json.dumps(sorted(allowed_algorithm_ids)).encode()).hexdigest()[:20]
                 if allowed_algorithm_ids is not None else '')
        checkpoint_path = self.data_dir / "external_weight_downloads" / f"{project_id}{scope}.json"
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        plan = (self.weight_download_plan(project_id=project_id, allowed_algorithm_ids=allowed_algorithm_ids)
                if allowed_algorithm_ids is not None else self.weight_download_plan(project_id=project_id))
        budget = max(1, min(int(limit), 100))
        counts = plan["counts"]
        summary: Dict[str, Any] = {
            "attempted": 0, "downloaded": 0, "failed": 0,
            # ``skipped`` keeps its original meaning: already complete assets this
            # pass did not need to touch (verified file + archived artifact).
            "skipped": int(counts.get(WEIGHT_STATE_DONE) or 0),
            "remaining": 0,
            "storage_retried": 0, "storage_uploaded": 0, "storage_failed": 0,
            "storage_unconfigured": int(counts.get(WEIGHT_STATE_STORAGE_UNCONFIGURED) or 0),
            "unclassified": int(counts.get(WEIGHT_STATE_UNCLASSIFIED) or 0),
            "done": int(counts.get(WEIGHT_STATE_DONE) or 0),
            "local_missing": int(counts.get(WEIGHT_STATE_LOCAL_MISSING) or 0),
            "skipped_versions": plan["skipped_versions"],
        }
        results: Dict[str, str] = {}
        downloads = [item for item in plan["needs"] if item["state"] == WEIGHT_STATE_NEEDS_DOWNLOAD]
        uploads = [item for item in plan["needs"] if item["state"] == WEIGHT_STATE_NEEDS_UPLOAD]
        # Fairness: weights that keep failing go last so they cannot starve the
        # healthy tail, and a slice of the budget is reserved for OSS archives so
        # download work never starves registration for a whole run.
        failures = self._weight_failure_counts(checkpoint_path, project_id)
        downloads.sort(key=lambda item: failures.get(self._weight_identity(item), 0))
        uploads.sort(key=lambda item: failures.get(self._weight_identity(item), 0))
        download_budget = max(0, budget - min(len(uploads), max(1, budget // 2)))
        if budget <= 1 and uploads and downloads:
            # One slot and two runnable lanes: alternate them across batches so
            # neither a failing download nor a failing archive owns the lane.
            lane_turn = self._weight_lane_turn(checkpoint_path)
            download_budget = 0 if lane_turn % 2 == 0 else 1
            summary["_lane_turn"] = lane_turn + 1
        processed_downloads = 0
        for entry in downloads:
            if should_cancel is not None and should_cancel():
                raise InterruptedError("external weight download cancelled")
            if summary["attempted"] >= download_budget:
                break
            key = f"{entry['algorithm_id']}::{entry['version_id']}::{entry['weight_id']}"
            summary["attempted"] += 1
            processed_downloads += 1
            if on_progress is not None:
                on_progress({**summary, "current_item": key, "stage": "downloading"})
            try:
                outcome = self.download_weight(
                    project_id=project_id,
                    algorithm_id=entry["algorithm_id"],
                    version_id=entry["version_id"],
                    weight_id=entry["weight_id"],
                    allow_private=allow_private,
                    on_checking=(lambda: on_progress({**summary, "current_item": key, "stage": "checking_weight"}))
                    if on_progress is not None else None,
                )
            except InterruptedError:
                raise
            except Exception as error:
                summary["failed"] += 1
                results[key] = f"FAILED: {str(error)[:300]}"
                failures[self._weight_identity(entry)] = (
                    int(failures.get(self._weight_identity(entry), 0)) + 1
                )
            else:
                weight = (outcome or {}).get("weight") or {}
                if (outcome or {}).get("superseded"):
                    # A superseded transfer is not useful progress for this content.
                    summary["superseded"] = int(summary.get("superseded") or 0) + 1
                    results[key] = "SUPERSEDED_BY_REMOTE_CHANGE"
                    summary["_failures"] = failures
                    self._write_weight_checkpoint(checkpoint_path, project_id, results, summary)
                    if on_progress is not None:
                        on_progress({**summary, "current_item": key, "stage": "weight_checkpointed"})
                    continue
                storage = str(weight.get("storage_status") or "").upper()
                if storage == "UPLOADED" or weight.get("asset_status") in {
                    "UNVERIFIED_ROLE", "CHIP_UNKNOWN",
                }:
                    summary["downloaded"] += 1
                elif storage in {"FAILED", "REGISTRATION_FAILED"}:
                    summary["downloaded"] += 1
                    summary["storage_failed"] += 1
                else:
                    summary["downloaded"] += 1
                results[key] = f"DOWNLOADED:{weight.get('local_sha256') or ''}"
            summary["_failures"] = failures
            self._write_weight_checkpoint(checkpoint_path, project_id, results, summary)
            if on_progress is not None:
                on_progress({**summary, "current_item": key, "stage": "weight_checkpointed"})
        processed_uploads = 0
        for entry in uploads:
            if summary["attempted"] >= budget:
                break
            if should_cancel is not None and should_cancel():
                raise InterruptedError("external weight download cancelled")
            key = f"{entry['algorithm_id']}::{entry['version_id']}::{entry['weight_id']}"
            summary["attempted"] += 1
            processed_uploads += 1
            summary["storage_retried"] += 1
            try:
                outcome = self.retry_weight_storage(
                    project_id=project_id,
                    algorithm_id=entry["algorithm_id"],
                    version_id=entry["version_id"],
                    weight_id=entry["weight_id"],
                )
            except Exception as error:
                summary["storage_failed"] += 1
                results[key] = f"STORAGE_FAILED: {str(error)[:300]}"
                identity = self._weight_identity(entry)
                failures[identity] = int(failures.get(identity, 0)) + 1
            else:
                if outcome.get("ok"):
                    summary["storage_uploaded"] += 1
                    results[key] = "STORAGE_UPLOADED"
                else:
                    summary["storage_failed"] += 1
                    results[key] = f"STORAGE_FAILED: {outcome.get('reason') or ''}"
                    identity = self._weight_identity(entry)
                    failures[identity] = int(failures.get(identity, 0)) + 1
            summary["_failures"] = failures
            self._write_weight_checkpoint(checkpoint_path, project_id, results, summary)
            if on_progress is not None:
                on_progress({**summary, "current_item": key, "stage": "weight_checkpointed"})
        # The terminal summary must describe the real end state, not the plan this
        # batch started from: a just-downloaded file whose OSS archive failed is
        # not "unconfigured", and a repaired archive is not "failed".
        final_plan = (self.weight_download_plan(project_id=project_id, allowed_algorithm_ids=allowed_algorithm_ids)
                      if allowed_algorithm_ids is not None else self.weight_download_plan(project_id=project_id))
        final_counts = final_plan["counts"]
        summary.update({
            "remaining": len(final_plan["needs"]),
            "done": int(final_counts.get(WEIGHT_STATE_DONE) or 0),
            "storage_unconfigured": int(final_counts.get(WEIGHT_STATE_STORAGE_UNCONFIGURED) or 0),
            "storage_failed": max(int(summary["storage_failed"]), int(final_counts.get(WEIGHT_STATE_NEEDS_UPLOAD) or 0)),
            "unclassified": int(final_counts.get(WEIGHT_STATE_UNCLASSIFIED) or 0),
            "local_missing": int(final_counts.get(WEIGHT_STATE_LOCAL_MISSING) or 0),
        })
        summary["_failures"] = failures
        checksum = self._write_weight_checkpoint(checkpoint_path, project_id, results, summary)
        return {
            "ok": True,
            **summary,
            "checkpoint": str(checkpoint_path.relative_to(self.data_dir)),
            "checkpoint_sha256": checksum,
            "cache_scope": plan["cache_scope"],
            "storage_configured": plan["storage_configured"],
        }

    def _write_weight_checkpoint(
        self,
        path: Path,
        project_id: str,
        results: Mapping[str, str],
        summary: Mapping[str, Any],
    ) -> str:
        """Durable progress evidence; it never decides what still needs work."""
        document = {
            "schema_version": 2,
            "project_id": str(project_id),
            "updated_at": utc_now(),
            "failures": dict(summary.get("_failures") or {}),
            "lane_turn": int(summary.get("_lane_turn") or self._weight_lane_turn(path)),
            "summary": {key: summary[key] for key in (
                "attempted", "downloaded", "failed", "storage_retried",
                "storage_uploaded", "storage_failed", "remaining",
            )},
            "completed": dict(results),
        }
        payload = json.dumps(document, ensure_ascii=False, indent=2)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(path)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _resolve_weight_url(self, file_path: str) -> tuple[str, bool]:
        """Resolve an http URL or a trusted configured OSS/S3 object reference."""
        value = str(file_path or "").strip()
        parsed = urlparse(value)
        if parsed.scheme in {"http", "https"}:
            return value, False
        if parsed.scheme not in {"oss", "s3"} or not parsed.netloc or not parsed.path:
            raise PlatformError(
                "EXTERNAL_WEIGHT_FILE_URI_UNSUPPORTED",
                "不支持的权重文件地址",
                value[:300],
                "仅支持 HTTP(S) 或已配置存储源的 oss://、s3:// 对象地址。",
                422,
            )
        from .storage import open_default_storage_source_repository
        from .storage.factory import StorageProviderFactory
        sources = open_default_storage_source_repository(self.data_dir)
        source = next(
            (
                row for row in sources.list()
                if row.enabled and str(row.type).lower() == parsed.scheme
                and str(row.config.get("bucket") or "") == parsed.netloc
            ),
            None,
        )
        if source is None:
            raise PlatformError(
                "EXTERNAL_WEIGHT_STORAGE_NOT_CONFIGURED",
                "权重对象存储源未配置",
                f"{parsed.scheme}://{parsed.netloc}",
                "请在存储配置中添加并启用对应 Bucket 后重试。",
                409,
            )
        secret = {}
        if source.secret_ref:
            secret = SecretCredentialStore(self.secret_store_factory()).get(source.secret_ref) or {}
        provider = StorageProviderFactory(
            data_dir=self.data_dir,
            project_dir=self.data_dir / "projects" / str(source.id),
            credentials={source.id: secret},
        ).create(source)
        key = parsed.path.lstrip("/")
        url = provider.generate_preview_url(key, expires_seconds=900)
        if not url:
            raise PlatformError(
                "EXTERNAL_WEIGHT_DOWNLOAD_URL_UNAVAILABLE",
                "存储源无法生成权重下载地址",
                f"{source.id}/{key}",
                "请检查存储源签名配置或对象是否存在。",
                409,
            )
        return str(url), True


    def resolve_training_base(self, *, project_id: str, algorithm_id: str) -> Dict[str, Any]:
        """The single authoritative answer for a plain iteration's base version."""
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        algorithm = open_algorithm_repository(algorithms_path).read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        versions = []
        for row in algorithm.get("versions") or []:
            if isinstance(row, Mapping):
                model_path = str(row.get("pretrained_model_path") or "")
                versions.append({**row, "pretrained_file_missing": bool(model_path and not Path(model_path).is_file())})
        resolution = resolve_base_from_versions(versions)
        # The read page and task creation must name the same version. Instead of
        # re-implementing admission in the browser, expose what creation would
        # freeze for a plain iteration through the same owner.
        from types import SimpleNamespace

        from .training_create_service import resolve_base_admission

        try:
            frozen = resolve_base_admission(
                asset_algorithm=algorithm,
                payload=SimpleNamespace(base_version_id=""),
                reference_version_id=str(algorithm.get("current_version_id") or ""),
                resolution=resolution,
            )
            creation_base = {
                "allowed": True, "version_id": frozen,
                "code": "", "message": "", "solution": "",
            }
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {}
            creation_base = {
                "allowed": False, "version_id": "",
                "code": str(detail.get("code") or "TRAINING_BASE_NOT_READY"),
                "message": str(detail.get("message") or ""),
                "solution": str(detail.get("solution") or ""),
            }
        source_type = str(algorithm.get("source_type") or "").strip().upper()
        provider_type = str(algorithm.get("provider_type") or "").strip().upper()
        external = source_type in {"EXTERNAL", "EXTERNAL_IMPORT"} or provider_type in {
            "EXTERNAL", "CHANGLIAN", "XINCHANGLIAN",
        }

        def version_identity(version_id: str) -> Dict[str, Any] | None:
            row = next((
                item for item in versions
                if str(item.get("id") or "") == str(version_id or "")
            ), None)
            if not isinstance(row, Mapping):
                return None
            model_path = str(
                row.get("stored_path") or row.get("pretrained_model_path") or ""
            ).strip()
            try:
                size_bytes = int(
                    row.get("size_bytes") or row.get("pretrained_size_bytes") or 0
                )
            except (TypeError, ValueError):
                size_bytes = 0
            from .model_provenance import is_external_version
            row_external = is_external_version(row)
            return {
                "version_id": str(row.get("id") or ""),
                "version_name": str(row.get("version_name") or row.get("version_no") or ""),
                "model_name": str(row.get("model_name") or (Path(model_path).name if model_path else "")),
                "file_name": Path(model_path).name if model_path else "",
                "path": model_path,
                "size_bytes": size_bytes,
                "size_mb": round(size_bytes / (1024 * 1024), 2) if size_bytes else 0,
                "source": "新畅联正式 PT" if row_external else "本平台训练产物",
                "source_type": str(row.get("source_type") or ""),
                "model_origin": str(row.get("model_origin") or ""),
                "training_status": str(row.get("training_status") or ""),
                "pretrained_ready": row.get("pretrained_ready") is True,
                "security_status": str(row.get("pretrained_security_status") or ""),
                "artifact_verified": row.get("artifact_verified") is True,
            }

        if creation_base.get("allowed") and creation_base.get("version_id"):
            identity = version_identity(str(creation_base.get("version_id") or ""))
            if identity is None:
                creation_base.update({
                    "allowed": False,
                    "code": "TRAINING_BASE_IDENTITY_UNAVAILABLE",
                    "message": "正式训练基座版本身份无法读取",
                    "solution": "请刷新算法版本状态后重试。",
                })
            else:
                creation_base.update(identity)
        effective_brief = dict(resolution.get("effective_base_version") or {})
        effective_identity = version_identity(str(effective_brief.get("version_id") or ""))
        if effective_brief and effective_identity is not None:
            effective_brief.update(effective_identity)
            resolution["effective_base_version"] = effective_brief
        return {
            "ok": True,
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "external": external,
            "creation_base": creation_base,
            **resolution,
        }
    def version_states(self, *, project_id: str, algorithm_id: str) -> Dict[str, Any]:
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        algorithm = open_algorithm_repository(algorithms_path).read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        versions = [dict(row) for row in algorithm.get("versions") or [] if isinstance(row, Mapping)]
        ordered = sorted(versions, key=_version_sort_key, reverse=True)
        trainable = [row for row in ordered if is_trainable_version(row, "ultralytics")]
        pretrained = [row for row in ordered if row.get("pretrained_eligible") is True]
        def brief(row):
            return None if row is None else {
                "version_id": str(row.get("id") or ""),
                "version_name": str(row.get("version_name") or ""),
                "version_no": str(row.get("version_no") or row.get("external_version_no") or ""),
                "training_status": str(row.get("training_status") or ""),
                "source_type": str(row.get("source_type") or ""),
                "artifact_verified": row.get("artifact_verified"),
                "pretrained_eligible": row.get("pretrained_eligible") is True,
                "pretrained_ready": row.get("pretrained_ready") is True,
                "pretrained_security_status": str(row.get("pretrained_security_status") or ""),
            }
        current_id = str(algorithm.get("current_version_id") or "")
        current = next((row for row in versions if str(row.get("id")) == current_id), None) if current_id else None
        return {
            "ok": True, "project_id": str(project_id), "algorithm_id": str(algorithm_id),
            "current": brief(current),
            "latest": brief(ordered[0] if ordered else None),
            "latest_trainable": brief(trainable[0] if trainable else None),
            "latest_pretrained": brief(pretrained[0] if pretrained else None),
            "version_count": len(versions),
        }

    def pretrained_bases(self, *, project_id: str, algorithm_id: str) -> list[Dict[str, Any]]:
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        algorithm = open_algorithm_repository(algorithms_path).read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        rows = []
        for version in algorithm.get("versions") or []:
            if not isinstance(version, Mapping) or version.get("pretrained_eligible") is not True:
                continue
            rows.append({
                "version_id": str(version.get("id") or ""),
                "version_name": str(version.get("version_name") or ""),
                "external_version_no": str(version.get("external_version_no") or ""),
                "sha256": str(version.get("pretrained_sha256") or ""),
                "size_bytes": int(version.get("pretrained_size_bytes") or 0),
                "class_count": int(version.get("class_count") or 0),
                "labels": list(version.get("label_schema") or []),
                "task": str(version.get("pretrained_task") or ""),
                "yolo_version": str(version.get("pretrained_yolo_version") or ""),
                "source_weight_id": str(version.get("pretrained_source_weight_id") or ""),
                "ready": version.get("pretrained_ready") is True
                and Path(str(version.get("pretrained_model_path") or "")).is_file(),
                "security_status": str(version.get("pretrained_security_status") or ""),
                # Bounded public code for the real reason; the UI maps known codes
                # to actionable Chinese instead of showing a bare English token.
                "security_detail": str(
                    version.get("pretrained_security_detail")
                    or version.get("pretrained_inspection_error")
                    or ""
                )[:200],
            })
        return rows

    def external_weights(
        self, *, project_id: str, algorithm_id: str, version_id: str,
    ) -> list[Dict[str, Any]]:
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        algorithm = open_algorithm_repository(algorithms_path).read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        version = next(
            (row for row in algorithm.get("versions", [])
             if isinstance(row, Mapping) and str(row.get("id")) == str(version_id)),
            None,
        )
        if version is None:
            raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", str(version_id), "请刷新版本列表。", 404)
        active = self._active_weight_download_task(project_id)
        rows = version.get("external_weights") or []
        if not version.get("pretrained_source_conflict") and len(_visible_pt_weight_ids(rows)) > 1:
            version = {**version, "pretrained_source_conflict": True}
        items = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            state, reason = external_weight_processing(version, row)
            if state == "TRAINABLE" and not Path(str(version.get("pretrained_model_path") or "")).is_file():
                state, reason = "LOCAL_FILE_MISSING", "本机无法读取已核验的 PT 文件"
            if (active and active.lease_expires_at
                    and datetime.fromisoformat(active.lease_expires_at.replace("Z", "+00:00")) > datetime.now(timezone.utc)
                    and active.current_item == f"{algorithm_id}::{version_id}::{row.get('weight_id')}"):
                if active.stage in {"downloading", "checking_weight"}:
                    state = "CHECKING" if active.stage == "checking_weight" else "DOWNLOADING"
            label = {
                "WEIGHT_MISSING": "权重缺失", "REMOTE_CHANGED": "内容变化",
                "LOCAL_FILE_MISSING": "本机文件不可用",
                "DOWNLOAD_FAILED": "下载失败", "PT_SOURCE_CONFLICT": "PT 身份冲突",
                "UNCLASSIFIED": "格式、角色或芯片待确认", "PENDING_DOWNLOAD": "待下载",
                "DOWNLOADING": "下载中", "CHECKING": "安全校验中",
                "PENDING_CHECK": "已下载，待安全校验", "TRAINABLE": "可继承",
                "REMOTE_DIGEST_MISSING": "远端摘要缺失", "ARCHIVED": "已归档",
                "ARCHIVE_PENDING": "待归档", "INCOMPATIBLE": "训练格式不兼容",
                "INVALID": "安全校验失败", "SANDBOX_UNAVAILABLE": "校验环境不可用",
                "UNKNOWN": "安全资格未知",
            }.get(state, state)
            items.append({**row, "processing_status": state, "processing_label": label, "processing_reason": reason})
        return items

    def download_weight(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        weight_id: str,
        url: str | None = None,
        allow_private: bool = False,
        on_checking: Callable[[], None] | None = None,
    ) -> Dict[str, Any]:
        """Download one Weight, or reuse this platform's own model for it.

        ``download_status`` only ever describes local bytes; the OSS registration
        is owned by the ModelArtifact row. A failed archive therefore never
        reports a completed asset. The remote identity frozen before the transfer
        is re-checked inside the version fence, so a newer remote snapshot is
        never overwritten by a finished older download.
        """
        algorithms_path = self.data_dir / "projects" / str(project_id) / "algorithms.json"
        repository = open_algorithm_repository(algorithms_path)
        algorithm = repository.read_one(str(algorithm_id))
        if not isinstance(algorithm, dict):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id), "请刷新算法列表。", 404)
        version = next(
            (row for row in algorithm.get("versions", [])
             if isinstance(row, Mapping) and str(row.get("id")) == str(version_id)),
            None,
        )
        if version is None:
            raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", str(version_id), "请刷新版本列表。", 404)
        weights = [dict(row) for row in version.get("external_weights") or [] if isinstance(row, Mapping)]
        position = next((index for index, row in enumerate(weights) if str(row.get("weight_id")) == str(weight_id)), None)
        if position is None:
            raise PlatformError("EXTERNAL_WEIGHT_NOT_FOUND", "外部权重不存在", str(weight_id), "请重新同步历史版本。", 404)
        weight = weights[position]
        from .algorithm_repository import open_retirement_mutation_store
        from .model_artifacts import authorize_model_delivery_effect, model_delivery_reservation
        from .version_retirement_store import issue_delivery_evidence

        project_id, algorithm_id, version_id, weight_id = map(str, (project_id, algorithm_id, version_id, weight_id))
        store, scope = open_retirement_mutation_store(algorithms_path)
        key = f"{version_id}:{weight_id}"
        request = [key, str(url or weight.get("file_path") or ""), weight.get("file_sha256"), weight.get("file_size")]
        digest = hashlib.sha256(json.dumps(request, ensure_ascii=False).encode()).hexdigest()
        reservation = store.reserve(**scope, algorithm_id=algorithm_id, version_id=version_id, writer="external_weight",
                                    kind="external_weight_download", owner=f"weight-download:{key}",
                                    steps=["download"], ttl_seconds=3600)
        with model_delivery_reservation(self.data_dir, project_id, algorithm_id, version_id, reservation):
            observe = authorize_model_delivery_effect(self.data_dir, project_id, algorithm_id, version_id,
                                                      "weight_cache_download", key, request_digest=digest)
            result = self._download_weight_reserved(project_id, algorithm_id, version_id, weight_id, version, weight,
                                                    url=url, allow_private=allow_private, on_checking=on_checking)
            persisted_algorithm = repository.read_one(algorithm_id) or {}
            persisted_version = next((row for row in persisted_algorithm.get("versions", []) if row.get("id") == version_id), {})
            persisted = next((row for row in persisted_version.get("external_weights", []) if str(row.get("weight_id")) == weight_id), {})
            superseded = result.get("superseded") is True
            if persisted == result["weight"] and (superseded or persisted.get("download_status") == "DOWNLOADED"):
                proof = {"verdict": "done", "natural_key": key, "project_id": project_id, "algorithm_id": algorithm_id,
                         "version_id": version_id, "weight_id": weight_id,
                         "local_sha256": str(persisted.get("superseded_local_sha256" if superseded else "local_sha256") or ""),
                         "download_status": "SUPERSEDED" if superseded else persisted["download_status"],
                         "artifact_id": "" if superseded else str(persisted.get("artifact_id") or "")}
                observe(proof)
                store.complete_reservation(**scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                                           evidence=issue_delivery_evidence(reservation, {"download": proof}))
        return result

    def _download_weight_reserved(self, project_id, algorithm_id, version_id, weight_id, version, weight, *, url, allow_private, on_checking=None):
        classification = classify_external_weight(weight)

        reused = self._reusable_local_weight_asset(
            project_id=project_id, version=version, weight=weight,
        )
        if reused is not None:
            artifact = reused["artifact"]
            source_path = str(artifact.get("source_path") or "")
            local_size = 0
            local_mtime_ns = 0
            if source_path:
                try:
                    info = Path(source_path).stat()
                    local_size, local_mtime_ns = int(info.st_size), int(info.st_mtime_ns)
                except OSError:
                    local_size = local_mtime_ns = 0
            if not source_path:
                raise PlatformError(
                    "EXTERNAL_WEIGHT_LOCAL_ARTIFACT_MISSING", "本地复用产物缺少文件路径",
                    str(weight_id), "请重新归档该本地模型产物后重试。", 409,
                )
            try:
                source_size = int(Path(source_path).stat().st_size)
            except OSError as error:
                raise PlatformError(
                    "EXTERNAL_WEIGHT_LOCAL_ARTIFACT_MISSING", "本地复用产物文件不存在",
                    f"{weight_id}:{error}", "请重新归档该本地模型产物后重试。", 409,
                ) from error
            if source_size != int(artifact.get("size_bytes") or 0):
                raise PlatformError(
                    "EXTERNAL_WEIGHT_LOCAL_ARTIFACT_CHANGED", "本地复用产物大小与正式记录不一致",
                    str(weight_id), "请重新核验并归档该本地模型产物。", 409,
                )
            digest = hashlib.sha256()
            with Path(source_path).open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != str(artifact.get("sha256") or "").strip().lower():
                raise PlatformError(
                    "EXTERNAL_WEIGHT_LOCAL_ARTIFACT_CHANGED", "本地复用产物内容 SHA256 与正式记录不一致",
                    str(weight_id), "请重新核验并归档该本地模型产物。", 409,
                )
            patched = self._patch_weight_record(
                project_id=project_id, algorithm_id=algorithm_id,
                version_id=version_id, weight_id=weight_id,
                weight_fields={
                    "download_status": "DOWNLOADED",
                    "local_path": source_path,
                    "local_sha256": str(artifact.get("sha256") or "").strip().lower(),
                    "file_size": int(artifact.get("size_bytes") or 0),
                    "local_verified_size": local_size,
                    "local_verified_mtime_ns": local_mtime_ns,
                    "artifact_verified": True,
                    "remote_sha256_verified": True,
                    "remote_sha256_missing": False,
                    "artifact_id": str(artifact.get("artifact_id") or ""),
                    "artifact_uploaded": True,
                    "storage_status": "UPLOADED",
                    "storage_error": "",
                    "weight_role": classification["role"],
                    "artifact_target": classification["target"],
                    "asset_status": "REUSED_LOCAL_ASSET",
                    "asset_status_reason": "",
                    "source_origin": "local_training",
                    "reuse_evidence": "local_publication_mapping_and_model_artifact",
                    "reused_from_algorithm_id": reused["algorithm_id"],
                    "reused_from_version_id": reused["version_id"],
                    "reused_artifact_id": str(artifact.get("artifact_id") or ""),
                    "downloaded_at": weight.get("downloaded_at") or utc_now(),
                    "reused_at": utc_now(),
                },
                expect_remote_sha=str(weight.get("file_sha256") or "").strip().lower(),
                expect_remote_size=int(weight.get("file_size") or 0),
                expect_remote_path=str(weight.get("file_path") or ""),
            )
            return {
                "ok": True, "weight": patched["weight"], "version": {},
                "reused": True, "superseded": bool(patched.get("superseded")),
            }

        target_url = str(url or weight.get("file_path") or "").strip()
        if not target_url:
            raise PlatformError("EXTERNAL_WEIGHT_FILE_MISSING", "远端权重没有可下载文件地址", str(weight_id), "请在新畅联补充文件地址后重新同步。", 409)
        target_url, trusted_source = self._resolve_weight_url(target_url)
        cache_scope = self._weight_cache_scope()
        frozen_sha = str(weight.get("file_sha256") or "").strip().lower()
        frozen_size = int(weight.get("file_size") or 0)
        try:
            result = download_weight(
                data_dir=self.data_dir, weight=weight, url=target_url,
                allow_private=allow_private or trusted_source,
                cache_scope=cache_scope,
                weak_identity_scope=json.dumps([project_id, algorithm_id, version_id, str(weight.get("file_path") or url or "")]),
            )
        except WeightDownloadError as error:
            self._patch_weight_record(
                project_id=project_id, algorithm_id=algorithm_id,
                version_id=version_id, weight_id=weight_id,
                weight_fields={
                    "download_status": "FAILED",
                    "download_error": str(error)[:500],
                    "download_failed_at": utc_now(),
                },
                expect_remote_sha=frozen_sha, expect_remote_size=frozen_size,
                expect_remote_path=str(weight.get("file_path") or ""),
            )
            raise PlatformError("EXTERNAL_WEIGHT_DOWNLOAD_FAILED", "权重文件下载失败", str(error), "请检查文件地址、网络和校验信息后重试。", 502) from error
        if self._will_be_superseded(project_id, algorithm_id, version_id, weight):
            audit = self._patch_weight_record(
                project_id=project_id, algorithm_id=algorithm_id, version_id=version_id, weight_id=weight_id,
                weight_fields={"local_sha256": result["sha256"], "local_path": result["path"]},
                expect_remote_sha=frozen_sha, expect_remote_size=frozen_size,
                expect_remote_path=str(weight.get("file_path") or ""),
                superseded_only=True,
            )
            if audit.get("superseded"):
                return {"ok": True, "weight": audit["weight"], "version": {}, "reused": False, "superseded": True}
        local_file = Path(result["path"])
        local_size = 0
        local_mtime_ns = 0
        try:
            info = local_file.stat()
            local_size, local_mtime_ns = int(info.st_size), int(info.st_mtime_ns)
        except OSError:
            local_size = local_mtime_ns = 0
        weight.update({
            "download_status": "DOWNLOADED",
            "local_path": str(local_file.relative_to(self.data_dir)) if self.data_dir in local_file.parents else str(local_file),
            "local_sha256": result["sha256"],
            "file_size": result["size_bytes"],
            "local_verified_size": local_size,
            "local_verified_mtime_ns": local_mtime_ns,
            "artifact_verified": bool(result.get("remote_sha256_verified")),
            "remote_sha256_verified": bool(result.get("remote_sha256_verified")),
            "remote_sha256_missing": bool(result.get("remote_sha256_missing")),
            "downloaded_at": utc_now(),
            "cache_scope": str(result.get("cache_scope") or cache_scope),
            "content_key": str(result.get("content_key") or ""),
            "cache_origin": str(result.get("cache_origin") or ""),
            "weight_role": classification["role"],
            "artifact_target": classification["target"],
            "asset_status": "",
            "asset_status_reason": "",
        })
        weight.pop("download_error", None)
        version_patch: Dict[str, Any] = {}
        if not classification["registrable"]:
            weight["storage_status"] = ""
            weight["storage_error"] = ""
            weight["asset_status"] = (
                "CHIP_UNKNOWN" if classification["reason"] == "CHIP_UNKNOWN" else "UNVERIFIED_ROLE"
            )
            weight["asset_status_reason"] = classification["reason"]
        else:
            try:
                artifact = self._register_weight_artifact(
                    project_id=project_id, algorithm_id=algorithm_id,
                    version_id=version_id, version=version, weight=weight,
                    classification=classification, result=result,
                )
                weight["artifact_id"] = str(artifact.get("artifact_id") or "")
                weight["storage_status"] = str(artifact.get("storage_status") or "")
                weight["storage_error"] = str(artifact.get("storage_error") or "")
                weight["artifact_uploaded"] = str(weight["storage_status"]).upper() == "UPLOADED"
                if not weight["artifact_uploaded"]:
                    weight["asset_status"] = "STORAGE_PENDING"
                    weight["asset_status_reason"] = weight["storage_error"] or "OSS_NOT_ARCHIVED"
            except Exception as error:
                weight["storage_status"] = "REGISTRATION_FAILED"
                weight["storage_error"] = str(error)[:500]
                weight["artifact_uploaded"] = False
                weight["asset_status"] = "STORAGE_FAILED"
                weight["asset_status_reason"] = str(error)[:300]
        if classification["role"] == WEIGHT_ROLE_PT:
            if on_checking is not None:
                on_checking()
            self._apply_pretrained_evidence(
                weight=weight, version=version, weight_id=str(weight_id),
                path=local_file, result=result, version_patch=version_patch,
            )
            if version.get("qualification_invalidated_reason") in {
                "remote_pt_conflict_resolved", "remote_weight_unobserved",
            }:
                weight["pretrained_recheck_for"] = version.get("qualification_invalidated_at")
        self._invalidate_public_identity(version_patch)
        patched = self._patch_weight_record(
            project_id=project_id, algorithm_id=algorithm_id,
            version_id=version_id, weight_id=weight_id,
            weight_fields=weight,
            version_patch=version_patch,
            expect_remote_sha=frozen_sha, expect_remote_size=frozen_size,
            expect_remote_path=str(weight.get("file_path") or ""),
        )
        superseded = bool(patched.get("superseded"))
        return {
            "ok": True,
            "weight": patched["weight"],
            "version": {} if superseded else {
                key: value for key, value in patched["version_patch"].items()
                if key != "external_weights"
            },
            "reused": False,
            "superseded": superseded,
        }

    def _apply_pretrained_evidence(
        self,
        *,
        weight: Dict[str, Any],
        version: Mapping[str, Any],
        weight_id: str,
        path: Path,
        result: Mapping[str, Any],
        version_patch: Dict[str, Any],
    ) -> None:
        """Security evidence first; an unverified PT never becomes a training base."""
        remote_verified = bool(result.get("remote_sha256_verified"))
        security = self._pt_security_evidence(path, release_name=str(weight.get("file_name") or ""))
        verified = security.get("status") == "VERIFIED" and security.get("trainable") is True
        uploaded = str(weight.get("storage_status") or "").upper() == "UPLOADED"
        ready = bool(
            verified and remote_verified and uploaded
            and int(security.get("class_count") or 0) > 0
        )
        weight.update({
            "pretrained_eligible": bool(verified),
            "pretrained_ready": ready,
            "pretrained_security_status": str(security.get("status") or ""),
            "pretrained_security_source": str(security.get("source") or ""),
            "pretrained_security_detail": str(security.get("detail") or ""),
            "pretrained_remote_verified": remote_verified,
            "pretrained_inspected_at": utc_now(),
            "pretrained_inspection_error": (
                "" if verified else str(security.get("detail") or "")[:500]
            ),
        })
        if not verified:
            # Keep the download/archive facts, remove any training qualification.
            version_patch.update({
                "pretrained_eligible": False,
                "pretrained_ready": False,
                "pretrained_security_status": str(security.get("status") or ""),
                "pretrained_security_source": str(security.get("source") or ""),
                "pretrained_inspection_error": str(security.get("detail") or "")[:500],
            })
            return
        version_patch.update({
            "pretrained_model_path": str(path.resolve()),
            "pretrained_sha256": str(result["sha256"]),
            "pretrained_size_bytes": int(result["size_bytes"]),
            "pretrained_framework": str(security.get("framework") or "ultralytics"),
            "pretrained_source_weight_id": str(weight_id),
            "pretrained_eligible": True,
            "pretrained_ready": ready,
            "pretrained_security_status": "VERIFIED",
            "pretrained_security_source": str(security.get("source") or ""),
            "pretrained_inspection_error": "",
            "pretrained_yolo_version": "",
            "label_schema": list(security.get("labels") or []),
            "class_count": int(security.get("class_count") or 0),
            "pretrained_task": str(security.get("task") or ""),
        })

    def enqueue_weight_download(
        self,
        *,
        project_id: str,
        limit: int = WEIGHT_DOWNLOAD_TASK_LIMIT,
        trigger: str = "manual",
        force: bool = False,
    ) -> Dict[str, Any]:
        """The single owner that creates an external-weight download task.

        The plan (live file/digest/artifact evidence) and the active-task query
        make repeated syncs and repeated operator clicks idempotent. ``force``
        only keeps the historical manual endpoint behaviour (always answer with a
        task); it never bypasses the active-task dedupe.
        """
        from .task_runtime import TaskKind, TaskRecord
        project = str(project_id)
        if self.task_repository_factory is None or self.task_artifacts_factory is None:
            return {
                "ok": False, "accepted": False, "task": None,
                "reason": "TASK_RUNTIME_UNAVAILABLE",
            }
        # The sync thread and the heartbeat dispatcher may both see "no active
        # task" at the same instant. One cross-process lock closes that race; the
        # plan and the active-task query are re-evaluated inside it.
        digest = hashlib.sha256(project.encode("utf-8")).hexdigest()[:20]
        lock = FileLock(str(self.repository.root / f".weight-download-{digest}.lock"), timeout=5)
        try:
            lock.acquire()
        except Timeout:
            return {
                "ok": False, "accepted": False, "task": None,
                "reason": "DISPATCH_BUSY",
            }
        try:
            return self._enqueue_weight_download_locked(
                project=project, limit=limit, trigger=trigger, force=force,
                task_kind=TaskKind, task_record=TaskRecord,
            )
        finally:
            try:
                lock.release()
            except Exception:
                pass

    def _enqueue_weight_download_locked(
        self, *, project: str, limit: int, trigger: str, force: bool,
        task_kind: Any, task_record: Any,
    ) -> Dict[str, Any]:
        plan = self.weight_download_plan(project_id=project)
        if not plan["needs"] and not force:
            self.clear_download_demand(project)
            return {
                "ok": True, "accepted": False, "task": None,
                "reason": "NOTHING_PENDING", "counts": plan["counts"],
            }
        active = self._active_weight_download_task(project)
        if active is not None:
            self._write_download_demand(project, source=trigger, state="dispatched",
                                        last_task_id=str(getattr(active, "task_id", "")))
            return {
                "ok": True, "accepted": False, "task": active,
                "task_id": str(getattr(active, "task_id", "")),
                "reason": "ALREADY_ACTIVE", "counts": plan["counts"],
            }
        task_id = "extweights_" + uuid.uuid4().hex[:12]
        demand = self.read_download_demand(project) or {}
        if not demand:
            self.note_download_demand(project, source=trigger)
            demand = self.read_download_demand(project) or {}
        demand_revision = int(demand.get("revision") or 0)
        artifacts = self.task_artifacts_factory()
        artifacts.atomic_write_json(task_id, "request.json", {
            "project_id": project,
            "limit": max(1, min(int(limit), 100)),
            "trigger": str(trigger or "manual"),
            "demand_revision": demand_revision,
        })
        task = self.task_repository_factory().create(task_record.new(
            task_id, project, task_kind.EXTERNAL_WEIGHT_DOWNLOAD,
            "request.json", "external.weight.download",
            required_capabilities=("external.weight.download",),
        ))
        self._write_download_demand(
            project, source=str(trigger or "manual"), state="dispatched",
            last_task_id=task_id, revision=demand_revision,
        )
        return {
            "ok": True, "accepted": True, "task": task, "task_id": task_id,
            "reason": "CREATED", "counts": plan["counts"],
        }

    def record_weight_download_result(
        self,
        project_id: str,
        result: Mapping[str, Any],
        *,
        task_id: str = "",
        revision: int | None = None,
    ) -> Dict[str, Any] | None:
        """Turn one finished batch into continuation or failure-retry evidence.

        A batch that made progress never consumes the failure budget: batches are
        bounded by size, so a large project legitimately needs many rounds. Only a
        batch that ended with failures (and no progress) spends an attempt.
        """
        project = str(project_id)
        demand = self.read_download_demand(project)
        if demand is None:
            return None
        recorded_task, recorded_revision = self._demand_identity(demand)
        if task_id and recorded_task and recorded_task != str(task_id):
            # A newer task owns this demand; an older receipt cannot rewrite it.
            return None
        if revision is not None and recorded_revision != int(revision):
            return None
        remaining = int(result.get("remaining") or 0)
        failed = int(result.get("failed") or 0) + int(result.get("storage_failed") or 0)
        progressed = bool(
            int(result.get("downloaded") or 0) or int(result.get("storage_uploaded") or 0)
        )
        last_result = {
            "attempted": int(result.get("attempted") or 0),
            "downloaded": int(result.get("downloaded") or 0),
            "failed": int(result.get("failed") or 0),
            "storage_failed": int(result.get("storage_failed") or 0),
            "storage_uploaded": int(result.get("storage_uploaded") or 0),
            "remaining": remaining,
        }
        if remaining <= 0 and failed <= 0:
            self.clear_download_demand(project)
            return None
        failure_attempts = 0 if progressed else int(demand.get("failure_attempts") or 0) + 1
        progress_rounds = int(demand.get("progress_rounds") or 0) + (1 if progressed else 0)
        if failure_attempts > WEIGHT_DOWNLOAD_MAX_AUTO_ATTEMPTS:
            return self._write_download_demand(
                project, failure_attempts=failure_attempts,
                progress_rounds=progress_rounds, state="exhausted",
                next_attempt_at="", last_result=last_result,
            )
        next_at = (
            datetime.now(timezone.utc)
            + timedelta(seconds=self._demand_backoff_seconds(failure_attempts))
        ).isoformat() if failure_attempts else ""
        return self._write_download_demand(
            project, failure_attempts=failure_attempts,
            progress_rounds=progress_rounds, state="pending",
            next_attempt_at=next_at, last_result=last_result,
        )

    def _enqueue_weight_download_after_sync(
        self, project_id: str, final: Mapping[str, Any],
    ) -> Dict[str, Any]:
        if str(final.get("status") or "") not in {"success", "partial"}:
            return {"accepted": False, "reason": "SYNC_NOT_COMPLETED"}
        try:
            return self.enqueue_weight_download(project_id=project_id, trigger="sync")
        except Exception as error:
            # The committed sync receipt and the demand record remain the
            # recovery evidence; the Worker heartbeat dispatcher retries.
            return {
                "ok": False, "accepted": False, "reason": "ENQUEUE_FAILED",
                "detail": f"{type(error).__name__}: {str(error)[:300]}",
            }

    @staticmethod
    def _demand_due(demand: Mapping[str, Any], now_ts: float) -> bool:
        if str(demand.get("state") or "") == "exhausted":
            return False
        raw = str(demand.get("next_attempt_at") or "").strip()
        if not raw:
            return True
        try:
            due = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return True
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        return due.timestamp() <= now_ts

    def dispatch_weight_downloads(
        self, *, now: float | None = None, strict: bool = False,
    ) -> Dict[str, int]:
        """Consume persisted download demands from the existing Worker heartbeat."""
        totals = {
            "evaluated": 0, "dispatched": 0, "deferred": 0, "cleared": 0,
            "failed": 0, "recovered": 0,
        }
        if self.task_repository_factory is None or self.task_artifacts_factory is None:
            return totals
        if not self.external_integration_enabled():
            return totals
        now_ts = time.time() if now is None else float(now)
        now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        try:
            totals["recovered"] = self._recover_demands_from_sync_receipts(now_dt)
        except Exception:
            totals["failed"] += 1
        root = self.data_dir / "external_weight_downloads" / "_demands"
        try:
            paths = sorted(root.glob("*.json"))
        except OSError:
            return totals
        for path in paths:
            totals["evaluated"] += 1
            try:
                demand = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                totals["failed"] += 1
                continue
            if not isinstance(demand, dict):
                totals["failed"] += 1
                continue
            project = str(demand.get("project_id") or "").strip()
            if not project:
                totals["failed"] += 1
                continue
            try:
                if self._active_weight_download_task(project) is not None:
                    totals["deferred"] += 1
                    continue
                if str(demand.get("state") or "") == "exhausted":
                    totals["deferred"] += 1
                    continue
                if str(demand.get("state") or "") == "dispatched":
                    # The task that owned this demand ended without recording a
                    # result (crash/lease loss): count it as a failed attempt.
                    attempts = int(demand.get("failure_attempts") or 0) + 1
                    if attempts > WEIGHT_DOWNLOAD_MAX_AUTO_ATTEMPTS:
                        self._write_download_demand(
                            project, failure_attempts=attempts, state="exhausted",
                            next_attempt_at="",
                        )
                        totals["deferred"] += 1
                        continue
                    self._write_download_demand(
                        project, failure_attempts=attempts, state="pending",
                        next_attempt_at=(
                            datetime.fromtimestamp(now_ts, tz=timezone.utc)
                            + timedelta(seconds=self._demand_backoff_seconds(attempts))
                        ).isoformat(),
                    )
                    totals["deferred"] += 1
                    continue
                if not self._demand_due(demand, now_ts):
                    totals["deferred"] += 1
                    continue
                plan = self.weight_download_plan(project_id=project)
                if not plan["needs"]:
                    self.clear_download_demand(project)
                    totals["cleared"] += 1
                    continue
                outcome = self.enqueue_weight_download(
                    project_id=project, trigger="compensation",
                )
            except Exception:
                totals["failed"] += 1
                continue
            if outcome.get("accepted"):
                totals["dispatched"] += 1
            elif outcome.get("reason") == "ALREADY_ACTIVE":
                totals["deferred"] += 1
            elif outcome.get("reason") == "NOTHING_PENDING":
                totals["cleared"] += 1
            else:
                totals["failed"] += 1
        if strict and totals["failed"]:
            raise RuntimeError(f"external weight download dispatch failed: {totals}")
        return totals

    def sync(
        self,
        *,
        project_id: str,
        algorithms_path: Path,
        sync_type: Literal["manual", "auto"] = "manual",
        operation_id: str | None = None,
        migration_snapshot: Mapping[str, Any] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> Dict[str, Any]:
        self._assert_sync_active()

        if operation_id:
            operation = self.repository.sync_operation(project_id)
            if (
                not isinstance(operation, dict)
                or str(operation.get("operation_id") or operation.get("id") or "") != str(operation_id)
                or str(operation.get("status") or "") not in SYNC_OPERATION_ACTIVE_STATUSES
            ):
                raise PlatformError(
                    "EXTERNAL_PLATFORM_SYNC_OPERATION_LOST",
                    "新畅联同步状态已失效",
                    f"operation={operation_id}",
                    "请刷新同步状态后重新发起。",
                    409,
                )
        else:
            self.current_sync_operation(project_id)
            proposed = self._new_sync_operation(project_id, sync_type)
            claimed, current = self.repository.claim_sync_operation(project_id, proposed)
            if not claimed:
                raise PlatformError(
                    "EXTERNAL_PLATFORM_SYNC_BUSY",
                    "新畅联主数据同步正在进行",
                    f"项目 {project_id} 已有同步任务 {current.get('operation_id') or current.get('id')}。",
                    "请查看当前同步进度，不要重复发起。",
                    409,
                )
            operation = current
            operation_id = str(operation["operation_id"])

        sync_lock = self._sync_lock(project_id)
        try:
            sync_lock.acquire(timeout=0)
        except Timeout as error:
            self._update_sync_operation(
                project_id,
                str(operation_id),
                status="failed",
                current_phase="failed",
                finished_at=utc_now(),
                error="新畅联主数据同步正在进行",
                detail=f"项目 {project_id} 已有同步任务占用。",
                error_count=1,
            )
            raise PlatformError(
                "EXTERNAL_PLATFORM_SYNC_BUSY",
                "新畅联主数据同步正在进行",
                f"项目 {project_id} 已有同步任务占用。",
                "请查看当前同步进度，不要重复发起。",
                409,
            ) from error

        self._update_sync_operation(
            project_id,
            str(operation_id),
            status="running",
            current_phase="fetch_categories",
            **({'migration_scope': sorted(migration_snapshot['products'])} if migration_snapshot is not None else {}),
        )
        try:
            client = self._client()
            def check_cancel():
                if should_cancel and should_cancel():
                    raise InterruptedError('external migration cancelled')

            check_cancel()
            if migration_snapshot is not None and migration_snapshot['provider'] != _connection_fingerprint(client):
                raise PlatformError('MIGRATION_CONNECTION_CHANGED', '迁移连接已变化', '', '请重新预检。', 409)

            request_started = time.perf_counter()
            categories = flatten_category_tree(client.category_tree())
            self._update_sync_operation(
                project_id,
                str(operation_id),
                current_phase="fetch_products",
                last_request_duration_ms=int((time.perf_counter() - request_started) * 1000),
            )

            request_started = time.perf_counter()
            # Omitted status is an observation, never authoritative deletion proof.
            product_response = client.products(status="")
            if migration_snapshot is not None:
                _migration_complete_rows(product_response, _product_id, '算法产品')
            products = validated_product_snapshot(product_response)
            scope_ids = set(migration_snapshot['products']) if migration_snapshot is not None else None
            selected_products = [row for row in products if scope_ids is None or _product_id(row) in scope_ids]
            if migration_snapshot is not None and {_product_id(row):row for row in selected_products} != migration_snapshot['products']:
                raise PlatformError('MIGRATION_REMOTE_SCOPE_CHANGED', '迁移产品在预检后变化', '', '请重新预检。', 409)
            self._update_sync_operation(
                project_id,
                str(operation_id),
                current_phase="fetch_compute_platforms",
                total_products=len(products),
                last_request_duration_ms=int((time.perf_counter() - request_started) * 1000),
            )

            request_started = time.perf_counter()
            compute_platforms = _validated_compute_platforms(client.compute_platforms())
            self._update_sync_operation(
                project_id,
                str(operation_id),
                current_phase="fetch_analyses",
                last_request_duration_ms=int((time.perf_counter() - request_started) * 1000),
            )

            product_ids = [_product_id(product) for product in products]
            summary_index: Dict[str, list[Dict[str, Any]]] | None = None
            analysis_list_source = "per_product"
            analysis_list_fallback_reason = ""
            bulk_loader = getattr(client, "analysis_list_all", None)
            if callable(bulk_loader):
                self._update_sync_operation(
                    project_id,
                    str(operation_id),
                    current_phase="fetch_analysis_index",
                )
                request_started = time.perf_counter()
                try:
                    bulk_summaries = _validated_external_items(
                        bulk_loader(),
                        id_resolver=_analysis_id,
                        error_code="EXTERNAL_ANALYSIS_ID_MISSING",
                        entity_name="分析方式",
                    )
                    summary_index = _group_analysis_summaries_by_product(
                        bulk_summaries,
                        product_ids,
                    )
                    if summary_index is None:
                        analysis_list_source = "per_product_fallback"
                        analysis_list_fallback_reason = "analysis listAll 缺少 productId，已回退按产品读取"
                    else:
                        analysis_list_source = "list_all"
                except Exception as index_error:
                    # listAll is an optimization only. The existing
                    # listByProduct path remains the compatibility source for
                    # summaries, while getInfo remains the authoritative truth.
                    summary_index = None
                    analysis_list_source = "per_product_fallback"
                    analysis_list_fallback_reason = str(
                        getattr(index_error, "detail", index_error)
                    )[:500]
                self._update_sync_operation(
                    project_id,
                    str(operation_id),
                    current_phase="fetch_analyses",
                    analysis_list_source=analysis_list_source,
                    analysis_list_fallback_reason=analysis_list_fallback_reason,
                    last_request_duration_ms=int((time.perf_counter() - request_started) * 1000),
                )

            analyses_by_product: Dict[str, list[Dict[str, Any]]] = {}
            processed_products = 0
            for product in products:
                check_cancel()
                pid = _product_id(product)
                request_started = time.perf_counter()
                if summary_index is None:
                    summaries = _validated_external_items(
                        client.analyses(pid),
                        id_resolver=_analysis_id,
                        error_code="EXTERNAL_ANALYSIS_ID_MISSING",
                        entity_name=f"算法产品 {pid} 的分析方式",
                    )
                else:
                    summaries = list(summary_index.get(pid) or [])
                analyses_by_product[pid] = [
                    _analysis_detail_truth(client, summary, product_id=pid)
                    for summary in summaries
                ]
                processed_products += 1
                self._update_sync_operation(
                    project_id,
                    str(operation_id),
                    current_phase="fetch_analyses",
                    processed_products=processed_products,
                    total_products=len(products),
                    success_count=processed_products,
                    analysis_list_source=analysis_list_source,
                    analysis_list_fallback_reason=analysis_list_fallback_reason,
                    last_request_duration_ms=int((time.perf_counter() - request_started) * 1000),
                )

            synced_at = utc_now()
            digest = master_data_digest(
                categories=categories,
                products=products,
                analyses_by_product=analyses_by_product,
                compute_platforms=compute_platforms,
            )
            cache = {
                "schema_version": CACHE_SCHEMA_VERSION,
                "provider": "changlian",
                "synced_at": synced_at,
                "master_data_digest": digest,
                "categories": categories,
                "products": products,
                "analyses_by_product": analyses_by_product,
                "compute_platforms": compute_platforms,
            }
            previous_cache = self.repository.cache()
            reuses_cache = migration_snapshot is not None and bool(previous_cache.get('master_data_digest'))
            check_cancel()

            purge_summary = {"algorithms_purged": 0, "tasks_deleted": 0,
                             "artifacts_deleted": 0, "remote_objects_deleted": 0,
                             "publications_deleted": 0}
            self._update_sync_operation(project_id, str(operation_id), current_phase="cache_commit")
            if not reuses_cache:
                self.repository.save_cache(cache)
            try:
                self._update_sync_operation(project_id, str(operation_id), current_phase="algorithm_mirror_commit")
                mirror = mirror_products_to_algorithms(
                    algorithms_path=algorithms_path, products=selected_products, categories=categories,
                    analyses_by_product=analyses_by_product, provider=PROVIDER_CHANGLIAN,
                    synced_at=synced_at, master_digest=digest,
                    connection_fingerprint=_connection_fingerprint(client),
                    observe_absence=migration_snapshot is None,
                )
            except Exception:
                if not reuses_cache:
                    self.repository.save_cache(previous_cache)
                raise
            check_cancel()
            self._update_sync_operation(project_id, str(operation_id), current_phase="history_commit")
            history = sync_external_history(
                algorithms_path=algorithms_path, client=client, products=selected_products,
                data_dir=Path(self.data_dir), project_id=project_id,
                provider=PROVIDER_CHANGLIAN, synced_at=synced_at,
                remote_snapshot=migration_snapshot, should_cancel=should_cancel,
            )

            counts = {
                "categories": len(categories),
                "products": len(products),
                "analyses": sum(len(rows) for rows in analyses_by_product.values()),
                "compute_platforms": len(compute_platforms),
                **mirror,
                **history,
                **purge_summary,
            }
            if reuses_cache and previous_cache['master_data_digest'] != digest:
                counts['master_data_pending'] = len(selected_products)
            partial = bool(history.get("history_errors")) or bool(history.get("truncated"))
            finished_at = utc_now()
            final = self._update_sync_operation(
                project_id,
                str(operation_id),
                status="partial" if partial else "success",
                current_phase="completed",
                finished_at=finished_at,
                counts=counts,
                processed_products=len(products),
                total_products=len(products),
                success_count=len(products),
                error_count=int(history.get("history_errors") or 0),
            )
            if not final:
                raise PlatformError(
                    "EXTERNAL_PLATFORM_SYNC_RECEIPT_UNAVAILABLE",
                    "新畅联同步回执无法持久化",
                    f"operation={operation_id}",
                    "请查看后端状态后重新核验同步结果，不要重复执行远端写操作。",
                    503,
                )
            self.repository.append_history(final)
            # The committed receipt is the evidence: persist the download intent
            # before trying to create a task, so an exit between the two leaves a
            # demand the Worker heartbeat dispatcher can consume.
            if migration_snapshot is None:
                self.note_download_demand(project_id, source=f"sync:{sync_type}")
                weight_download = self._enqueue_weight_download_after_sync(project_id, final)
            else:
                weight_download = None
            return {
                "ok": True, "sync": final, "operation": final, "mirror": mirror,
                "weight_download": weight_download,
            }
        except Exception as error:
            if isinstance(error, InterruptedError):
                message, detail = '迁移已取消', ''
            elif isinstance(error, PlatformError):
                message = error.message
                detail = error.detail
            else:
                message = "新畅联同步失败"
                detail = str(error)
            failed = self._update_sync_operation(
                project_id,
                str(operation_id),
                status="failed",
                current_phase="failed",
                finished_at=utc_now(),
                error=message,
                detail=detail[:1000],
                error_count=1,
            ) or {
                **operation,
                "status": "failed",
                "finished_at": utc_now(),
                "error": message,
                "detail": detail[:1000],
                "error_count": 1,
            }
            self.repository.append_history(failed)
            if isinstance(error, (PlatformError, InterruptedError)):
                raise
            raise PlatformError(
                "EXTERNAL_PLATFORM_SYNC_FAILED",
                message,
                detail,
                "请先使用“测试连接”检查凭据和接口路径，再重新执行同步。",
                502,
            ) from error
        finally:
            try:
                sync_lock.release()
            except Exception:
                pass


    def auto_sync_due(self, *, now: Optional[datetime] = None) -> bool:
        config = self.repository.config()
        if str(config.get("mode") or "local") != "external":
            return False
        if not bool(config.get("auto_sync_enabled")):
            return False
        if not str(config.get("base_url") or "").strip():
            return False

        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        local_now = current.astimezone(AUTO_SYNC_TIMEZONE)
        due_slots = []
        for value in AUTO_SYNC_SCHEDULE_LOCAL_TIMES:
            hour, minute = (int(part) for part in value.split(":", 1))
            slot = local_now.replace(
                hour=hour,
                minute=minute,
                second=0,
                microsecond=0,
            )
            if slot <= local_now:
                due_slots.append(slot)
        if not due_slots:
            return False
        latest_due_slot = due_slots[-1].astimezone(timezone.utc)

        # Manual reconciliation must not consume a scheduled automatic slot.
        # Any automatic attempt (success or failure) consumes that slot so a
        # provider outage cannot cause every Worker heartbeat to hammer it.
        latest_auto = next(
            (
                item
                for item in self.repository.history()
                if str(item.get("sync_type") or "") == "auto"
            ),
            None,
        )
        if latest_auto is None:
            return True
        stamp = latest_auto.get("finished_at") or latest_auto.get("started_at")
        if not stamp:
            return True
        try:
            last_auto = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except ValueError:
            return True
        if last_auto.tzinfo is None:
            last_auto = last_auto.replace(tzinfo=timezone.utc)
        return last_auto.astimezone(timezone.utc) < latest_due_slot


def _provider_browser_response(value: Any) -> Any:
    """Keep provider int64 facts lossless in browser JSON; never alter null/empty values."""
    if isinstance(value, Mapping):
        return {str(key): _provider_browser_response(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_provider_browser_response(item) for item in value]
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > 2**53 - 1:
        return str(value)
    return value


class ExternalWeightDownloadPayload(BaseModel):
    url: str | None = None
    allow_private: bool = False


class ExternalMigrationScope(BaseModel):
    product_ids: list[str] = Field(min_length=1, max_length=32)


class ExternalMigrationRequest(ExternalMigrationScope):
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')


def external_algorithm_platform_router(
    *,
    data_dir: Path,
    get_project: Callable[[str], Any],
    algorithms_file: Callable[[str], Path],
    secret_store_factory: Callable[[], Any],
    task_repository_factory: Callable[[], Any] | None = None,
    task_artifacts_factory: Callable[[], Any] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v63/external-algorithm-platform", tags=["external-algorithm-platform"])
    service = ExternalAlgorithmPlatformService(
        data_dir=Path(data_dir),
        secret_store_factory=secret_store_factory,
        task_repository_factory=task_repository_factory,
        task_artifacts_factory=task_artifacts_factory,
    )
    @router.get("/config")
    def get_config():
        return {"ok": True, "config": service.public_config()}

    @router.put("/config")
    def save_config(payload: ExternalPlatformConfigPayload):
        # Only /mode may change the authoritative master switch. Older tabs
        # can still edit connection fields without re-enabling background I/O.
        return {"ok": True, "config": service.save(payload, preserve_mode=True)}

    @router.put("/mode")
    def set_integration_mode(payload: ExternalPlatformModePayload):
        return {"ok": True, "config": service.set_mode(payload)}

    @router.post("/test")
    def test_connection(payload: Optional[ExternalPlatformConfigPayload] = None):
        try:
            result = service.test_connection(payload)
        except PlatformError:
            raise
        except Exception as error:
            raise PlatformError(
                "EXTERNAL_PLATFORM_CONNECTION_FAILED",
                "新畅联连接测试失败",
                str(error),
                "请检查 API 地址、AccessKey / AccessSecret 和鉴权接口路径。",
                502,
            ) from error
        return result

    @router.post("/diagnostics")
    def diagnostics(payload: Optional[ExternalPlatformConfigPayload] = None):
        return service.diagnose(payload)

    @router.post("/provider/logout")
    def provider_logout():
        return {"ok": True, "response": service._client().logout()}

    @router.get("/provider/categories/tree")
    def provider_category_tree():
        return {"ok": True, "response": service._client().category_tree()}

    @router.get("/provider/categories/page")
    def provider_category_page(
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
        parentId: str = Query(default=""),
        categoryType: str = Query(default=""),
        categoryCode: str = Query(default=""),
        categoryName: str = Query(default=""),
    ):
        return {
            "ok": True,
            "response": service._client().category_page(
                page_num=pageNum,
                page_size=pageSize,
                parent_id=parentId,
                category_type=categoryType,
                category_code=categoryCode,
                category_name=categoryName,
            ),
        }

    @router.get("/provider/categories")
    def provider_category_list_all(
        categoryType: str = Query(default=""),
        categoryCode: str = Query(default=""),
        categoryName: str = Query(default=""),
        parentId: str = Query(default=""),
    ):
        return {
            "ok": True,
            "response": service._client().category_list_all(
                category_type=categoryType,
                category_code=categoryCode,
                category_name=categoryName,
                parent_id=parentId,
            ),
        }

    @router.get("/provider/products/page")
    def provider_product_page(
        request: Request,
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
    ):
        filters = {key: value for key, value in request.query_params.items() if key not in {"pageNum", "pageSize"}}
        return {"ok": True, "response": service._client().product_page(page_num=pageNum, page_size=pageSize, **filters)}

    @router.get("/provider/products")
    def provider_products(request: Request):
        return {"ok": True, "response": _provider_browser_response(service._client().products(**dict(request.query_params)))}

    @router.get("/provider/products/{product_id}")
    def provider_product_info(product_id: str):
        return {"ok": True, "response": service._client().product_info(product_id)}

    @router.get("/provider/analyses/page")
    def provider_analysis_page(
        request: Request,
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
    ):
        filters = {key: value for key, value in request.query_params.items() if key not in {"pageNum", "pageSize"}}
        return {"ok": True, "response": service._client().analysis_page(page_num=pageNum, page_size=pageSize, **filters)}

    @router.get("/provider/analyses/by-product/{product_id}")
    def provider_analyses_by_product(product_id: str):
        return {"ok": True, "response": service._client().analyses(product_id)}

    @router.get("/provider/analyses")
    def provider_analysis_list_all(request: Request):
        return {"ok": True, "response": service._client().analysis_list_all(**dict(request.query_params))}

    @router.get("/provider/analyses/{analysis_id}")
    def provider_analysis_info(analysis_id: str):
        return {"ok": True, "response": service._client().analysis_info(analysis_id)}

    @router.get("/provider/compute-platforms/page")
    def provider_compute_platform_page(
        request: Request,
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
    ):
        filters = {key: value for key, value in request.query_params.items() if key not in {"pageNum", "pageSize"}}
        return {"ok": True, "response": service._client().compute_platform_page(page_num=pageNum, page_size=pageSize, **filters)}

    @router.get("/provider/compute-platforms")
    def provider_compute_platforms(request: Request):
        return {"ok": True, "response": service._client().compute_platforms(**dict(request.query_params))}

    @router.get("/provider/versions/page")
    def provider_version_page(
        request: Request,
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
    ):
        filters = {key: value for key, value in request.query_params.items() if key not in {"pageNum", "pageSize"}}
        return {"ok": True, "response": service._client().version_page(page_num=pageNum, page_size=pageSize, **filters)}

    @router.get("/provider/versions/by-product/{product_id}")
    def provider_versions_by_product(product_id: str):
        return {"ok": True, "response": _provider_browser_response(service._client().version_list_by_product(product_id))}

    @router.get("/provider/versions/by-analysis/{analysis_id}")
    def provider_versions_by_analysis(analysis_id: str):
        return {"ok": True, "response": service._client().version_list_by_analysis(analysis_id)}

    @router.get("/provider/versions")
    def provider_version_list_all(request: Request):
        return {"ok": True, "response": service._client().version_list_all(**dict(request.query_params))}

    @router.post("/provider/versions")
    def provider_version_create(payload: ChangLianVersionMutationPayload):
        return {"ok": True, "response": service._client().version_create(payload.model_dump(exclude_none=True))}

    @router.put("/provider/versions/{algo_version_id}")
    def provider_version_edit(algo_version_id: str, payload: ChangLianVersionMutationPayload):
        body = payload.model_dump(exclude_none=True)
        body["algoVersionId"] = algo_version_id
        return {"ok": True, "response": service._client().version_edit(body)}

    @router.delete("/provider/versions/{algo_version_ids}")
    def provider_version_remove(
        algo_version_ids: str,
        confirm: bool = Query(default=False),
    ):
        if not confirm:
            raise PlatformError(
                "EXTERNAL_REMOTE_DELETE_CONFIRMATION_REQUIRED",
                "删除新畅联算法版本需要显式确认",
                "新畅联会同时删除该版本下全部算法权重文件。",
                "确认已核对远端版本后，使用 confirm=true 重新提交删除。",
                409,
            )
        ids = [value.strip() for value in algo_version_ids.split(",") if value.strip()]
        return {"ok": True, "response": service._client().version_remove(ids)}

    @router.get("/provider/versions/{algo_version_id}")
    def provider_version_info(algo_version_id: str):
        return {"ok": True, "response": service._client().version_info(algo_version_id)}

    @router.get("/provider/weights/page")
    def provider_weight_page(
        request: Request,
        pageNum: int = Query(..., ge=1),
        pageSize: int = Query(..., ge=1, le=500),
    ):
        filters = {key: value for key, value in request.query_params.items() if key not in {"pageNum", "pageSize"}}
        return {"ok": True, "response": _provider_browser_response(redact(service._client().weight_page(page_num=pageNum, page_size=pageSize, **filters)))}

    @router.get("/provider/weights/by-version/{algo_version_id}")
    def provider_weights_by_version(algo_version_id: str):
        return {"ok": True, "response": _provider_browser_response(service._client().weight_list_by_version(algo_version_id))}

    @router.get("/provider/weights/by-product/{product_id}")
    def provider_weights_by_product(
        product_id: str,
        algoVersionId: str = Query(default=""),
        computePlatformId: str = Query(default=""),
        computePlatformCode: str = Query(default=""),
    ):
        return {
            "ok": True,
            "response": service._client().weight_list_by_product(
                product_id,
                algo_version_id=algoVersionId,
                compute_platform_id=computePlatformId,
                compute_platform_code=computePlatformCode,
            ),
        }

    @router.post("/provider/weights")
    def provider_weight_create(payload: ChangLianWeightMutationPayload):
        return {"ok": True, "response": service._client().weight_create(payload.model_dump(exclude_none=True))}

    @router.put("/provider/weights/{weight_id}")
    def provider_weight_edit(weight_id: str, payload: ChangLianWeightMutationPayload):
        body = payload.model_dump(exclude_none=True)
        body["weightId"] = weight_id
        return {"ok": True, "response": service._client().weight_edit(body)}

    @router.delete("/provider/weights/{weight_ids}")
    def provider_weight_remove(
        weight_ids: str,
        confirm: bool = Query(default=False),
    ):
        if not confirm:
            raise PlatformError(
                "EXTERNAL_REMOTE_DELETE_CONFIRMATION_REQUIRED",
                "删除新畅联算法权重需要显式确认",
                str(weight_ids),
                "确认已核对远端权重后，使用 confirm=true 重新提交删除。",
                409,
            )
        ids = [value.strip() for value in weight_ids.split(",") if value.strip()]
        return {"ok": True, "response": service._client().weight_remove(ids)}

    @router.get("/provider/weights/{weight_id}")
    def provider_weight_info(weight_id: str, withTags: Optional[bool] = Query(default=None)):
        if not weight_id.isascii() or not weight_id.isdecimal() or not 0 < int(weight_id) <= 2**63 - 1:
            raise PlatformError("EXTERNAL_WEIGHT_ID_INVALID", "weightId 必须为有效的正 int64", "", status_code=400)
        client = service._client()
        response = client.weight_info(weight_id) if withTags is None else client.weight_info(weight_id, with_tags=withTags)
        return {"ok": True, "response": _provider_browser_response(redact(response))}

    @router.get("/training-preflight")
    def training_preflight(
        project_id: str = Query(..., min_length=1),
        algorithm_id: str = Query(..., min_length=1),
    ):
        get_project(project_id)
        return service.training_preflight(
            project_id=project_id,
            algorithms_path=algorithms_file(project_id),
            algorithm_id=algorithm_id,
        )

    @router.get("/readiness")
    def readiness(project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.readiness(algorithms_path=algorithms_file(project_id))

    @router.post("/projects/{project_id}/external-weights/download-task")
    def create_external_weight_download_task(
        project_id: str, limit: int = Query(default=20, ge=1, le=100),
    ):
        get_project(project_id)
        outcome = service.enqueue_weight_download(
            project_id=project_id, limit=limit, trigger="manual", force=True,
        )
        if outcome.get("reason") == "TASK_RUNTIME_UNAVAILABLE":
            raise PlatformError(
                "EXTERNAL_WEIGHT_TASK_RUNTIME_UNAVAILABLE",
                "外部权重下载任务运行时不可用",
                "task repository/artifacts are not configured",
                "请检查 Worker 运行时配置后重试。",
                503,
            )
        return {
            "ok": True,
            "task": outcome.get("task"),
            "accepted": bool(outcome.get("accepted")),
            "reason": str(outcome.get("reason") or ""),
        }

    @router.post("/projects/{project_id}/external-weights/download-pending")
    def download_pending_weights(project_id: str, limit: int = Query(default=20, ge=1, le=100)):
        get_project(project_id)
        return service.download_pending_weights(project_id=project_id, limit=limit)

    @router.get("/projects/{project_id}/external-weights/status")
    def external_weight_status(project_id: str):
        """Read-only split of remote, local-file, artifact and OSS facts."""
        get_project(project_id)
        plan = service.weight_download_plan(project_id=project_id)
        return {
            "ok": True,
            "project_id": project_id,
            "storage_configured": plan["storage_configured"],
            "counts": plan["counts"],
            "items": plan["items"],
            "skipped_versions": plan["skipped_versions"],
            "demand": service.read_download_demand(project_id),
        }

    @router.get("/projects/{project_id}/algorithms/{algorithm_id}/base-resolution")
    def base_resolution(project_id: str, algorithm_id: str):
        get_project(project_id)
        return service.resolve_training_base(project_id=project_id, algorithm_id=algorithm_id)

    @router.get("/projects/{project_id}/algorithms/{algorithm_id}/version-states")
    def version_states(project_id: str, algorithm_id: str):
        get_project(project_id)
        return service.version_states(project_id=project_id, algorithm_id=algorithm_id)

    @router.get("/projects/{project_id}/algorithms/{algorithm_id}/pretrained-bases")
    def pretrained_bases(project_id: str, algorithm_id: str):
        get_project(project_id)
        return {"ok": True, "items": service.pretrained_bases(
            project_id=project_id, algorithm_id=algorithm_id,
        )}

    @router.get("/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/external-weights")
    def external_weights(project_id: str, algorithm_id: str, version_id: str):
        get_project(project_id)
        return {"ok": True, "items": service.external_weights(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
        )}

    @router.post("/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/weights/{weight_id}/download")
    def download_external_weight(
        project_id: str, algorithm_id: str, version_id: str, weight_id: str,
        payload: ExternalWeightDownloadPayload | None = None,
    ):
        get_project(project_id)
        return service.download_weight(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
            weight_id=weight_id,
            url=payload.url if payload else None,
            allow_private=bool(payload.allow_private) if payload else False,
        )

    @router.post("/sync")
    def sync(project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.start_sync(
            project_id=project_id,
            algorithms_path=algorithms_file(project_id),
            sync_type="manual",
        )

    @router.get("/sync-operation")
    def sync_operation(project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return {
            "ok": True,
            "operation": service.current_sync_operation(project_id),
            "cleanup_summary": cleanup_summary(project_id),
        }

    @router.get('/migration/products')
    def migration_products(project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.migration_products()

    @router.post('/migration/preflight')
    def migration_preflight(payload: ExternalMigrationScope, project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.migration_preflight(project_id=project_id, algorithms_path=algorithms_file(project_id),
                                           product_ids=payload.product_ids)

    @router.post('/migration/tasks', status_code=202)
    def start_migration(payload: ExternalMigrationRequest, project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.enqueue_migration(project_id, payload.product_ids, payload.revision)

    @router.get('/migration/tasks/{task_id}')
    def migration_task(task_id: str, project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.migration_status(project_id, task_id)

    @router.post('/migration/tasks/{task_id}/{action}', status_code=202)
    def update_migration_task(task_id: str, action: Literal['cancel','retry'], project_id: str = Query(..., min_length=1)):
        get_project(project_id)
        return service.migration_status(project_id, task_id, action=action)

    def cleanup_repository(project_id):
        from .external_algorithm_cleanup import CleanupRepository
        get_project(project_id)
        return CleanupRepository(algorithms_file(project_id))

    def cleanup_summary(project_id):
        return cleanup_repository(project_id).summary()

    @router.get("/cleanup-operations")
    def cleanup_operations(project_id: str = Query(..., min_length=1),
                           limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
        repository = cleanup_repository(project_id)
        operations = repository.public_operations(limit=limit, offset=offset)
        total = sum(repository.summary().values())
        return {"ok": True, "items": operations, "total": total,
                "offset": offset, "limit": limit, "has_more": offset + limit < total,
                "next_offset": offset + limit if offset + limit < total else None}

    @router.get("/cleanup-operations/{operation_id}")
    def cleanup_operation_detail(operation_id: str, project_id: str = Query(..., min_length=1)):
        operation = cleanup_repository(project_id).public_operation(operation_id)
        if operation is None:
            raise PlatformError("EXTERNAL_CLEANUP_NOT_FOUND", "未找到该项目的清理记录", "", status_code=404)
        return {"ok": True, "operation": operation}

    @router.post("/cleanup-operations/{operation_id}/retry")
    def cleanup_operation_retry(operation_id: str, project_id: str = Query(..., min_length=1)):
        from .external_algorithm_cleanup import FAILED
        repository = cleanup_repository(project_id)
        operation = repository.get(operation_id)
        if operation is None:
            raise PlatformError("EXTERNAL_CLEANUP_NOT_FOUND", "未找到该项目的清理记录", "", status_code=404)
        if operation["state"] != FAILED:
            raise PlatformError("EXTERNAL_CLEANUP_NOT_RETRYABLE", "仅清理失败的任务可以重试", "", status_code=409)
        # Dispatch validates the original payload/task identity and retries the
        # same Durable task. No endpoint can submit deletion evidence or force.
        repository.dispatch(service.data_dir, retry_failed=True, operation_id=operation_id)
        return {"ok": True, "operation": repository.get(operation_id)}

    @router.get("/sync-history")
    def sync_history(limit: int = Query(default=20, ge=1, le=100)):
        return {"ok": True, "items": service.repository.history()[:limit]}

    @router.get("/interaction-logs/summary")
    def interaction_log_summary(hours: int = Query(default=24, ge=1, le=720)):
        return {"ok": True, "summary": service.audit.summary(provider="changlian", hours=hours)}

    @router.get("/interaction-logs")
    def interaction_logs(
        status: str = Query(default=""), operation: str = Query(default=""),
        project_id: str = Query(default=""), limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        return {
            "ok": True,
            "items": service.audit.list(
                provider="changlian", status=status, operation=operation, project_id=project_id,
                limit=limit, offset=offset,
            ),
        }

    @router.get("/interaction-logs/{log_id}")
    def interaction_log_detail(log_id: str):
        item = service.audit.get(log_id)
        if item is None:
            raise PlatformError("INTERACTION_LOG_NOT_FOUND", "交互日志不存在", log_id, "请刷新日志列表。", 404)
        return {"ok": True, "item": item}

    @router.get("/cache")
    def cache():
        current = service.repository.cache()
        return {
            "ok": True,
            "cache": {
                "provider": current.get("provider"),
                "synced_at": current.get("synced_at"),
                "categories": current.get("categories") or [],
                "products": current.get("products") or [],
                "analyses_by_product": current.get("analyses_by_product") or {},
                "compute_platforms": current.get("compute_platforms") or [],
            },
        }

    return router
