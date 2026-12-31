from __future__ import annotations

from .model_metadata import (yolo_architecture, frozen_weight_labels, snapshot_weight_labels, weight_model_metadata, model_metadata)

import hashlib
import json
import mimetypes
import re
import sqlite3
import threading
import uuid
import requests
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Literal, Mapping, Optional

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse, StreamingResponse
from filelock import FileLock, Timeout
from pydantic import BaseModel, Field

from .algorithms import list_algorithms, update_algorithm_version
from .compute_platform_catalog import (
    compute_platform_active,
    compute_platform_catalog,
    compute_platform_has_children,
    compute_platform_is_descendant,
    compute_platform_parent,
    local_chip_key,
)
from .errors import PlatformError
from .external_publish_request import (
    request_external_auto_publish_for_conversion_if_enabled,
    request_external_auto_publish_if_enabled,
    wait_for_external_publish_owner,
)
from .integration_audit import IntegrationAuditRepository
from .model_artifacts import (
    ArtifactOSSConfigPayload,
    ModelArtifactConfigPayload,
    ModelArtifactService,
    StorageTestPayload,
    SUCCESSFUL_CONVERSION_STATUSES as MODEL_ARTIFACT_SUCCESSFUL_CONVERSION_STATUSES,
    DELIVERY_QUALITY_SCHEMA,
    delivery_artifact_quality_preflight,
    model_delivery_version_fence,
    model_delivery_is_reserved,
    model_delivery_reservation,
    authorize_model_delivery_effect,
    apply_model_delivery_writeback,
    conversion_completion_rank,
)
from .external_algorithm_platform import (
    DEFAULT_CONFIG as EXTERNAL_PLATFORM_DEFAULT_CONFIG,
    PROVIDER_CHANGLIAN,
    SOURCE_EXTERNAL,
    ChangLianClient,
    ChangLianEndpoints,
    ExternalPlatformRepository,
    assert_external_algorithm_master_data_current,
    extract_items,
    _provider_browser_response,
)
from .secrets import SecretCredentialStore
from .storage import StorageProviderFactory, StorageSourceRepository


PUBLICATION_SCHEMA_VERSION = 4
DEFAULT_AUTO_PUBLISH_RETRY_SECONDS = 300
DEFAULT_REMOTE_RECONCILE_SECONDS = 6 * 3600
DEFAULT_REMOTE_RECONCILE_RETRY_SECONDS = 15 * 60
DEFAULT_REMOTE_RECONCILE_BATCH = 20
SUCCESSFUL_VERSION_STATUSES = {"SUCCEEDED", "PARTIAL_SUCCESS", "DONE", "FINISHED", "COMPLETED"}
ACTIVE_CONVERSION_STATUSES = {"queued", "running", "waiting", "pending", "cancel_requested"}
# ModelArtifact is the canonical owner of conversion deliverability. Keep the
# external publisher on the exact same terminal set so an RKNN file that was
# successfully generated but still awaits real-board validation
# (blocked_by_hardware) is archived and appended to ChangLian instead of being
# silently skipped.
SUCCESSFUL_CONVERSION_STATUSES = frozenset(MODEL_ARTIFACT_SUCCESSFUL_CONVERSION_STATUSES)
TARGET_KEYS = ("onnx", "tensorrt", "ascend", "rockchip", "sophon", "paddle_inference", "original")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_segment(value: Any, fallback: str = "item") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-._")
    return (text or fallback)[:120]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _probe_artifact_public_url(url: str) -> None:
    try:
        response = requests.get(
            str(url),
            headers={"Range": "bytes=0-0", "Cache-Control": "no-cache"},
            timeout=10,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        raise PlatformError(
            "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
            "算法产物长期访问地址不可达",
            str(error),
            "OSS 已上传，但畅联云将使用的 filePath 当前不可访问。请检查 Bucket 访问策略、外网地址或 CDN。",
            409,
        ) from error
    try:
        if response.status_code not in {200, 206}:
            raise PlatformError(
                "MODEL_ARTIFACT_PUBLIC_URL_UNREACHABLE",
                "算法产物长期访问地址不可达",
                f"HTTP {response.status_code}: {url}",
                "OSS 已上传，但畅联云将使用的 filePath 当前不可访问。请检查 Bucket 访问策略、外网地址或 CDN。",
                409,
            )
    finally:
        response.close()


def _json_load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _remote_data(body: Any) -> Any:
    if not isinstance(body, dict):
        return body
    code = body.get("code")
    success = body.get("success")
    # code=0 is the primary contract.  200/SUCCESS are retained only as
    # legacy compatibility while the official int32 success-code enum is OPEN.
    if success is False or (code is not None and str(code) not in {"0", "200", "SUCCESS", "success"}):
        raise RuntimeError(str(body.get("message") or body.get("msg") or body.get("reason") or "新畅联返回失败"))
    if "data" in body:
        return body["data"]
    if "result" in body:
        return body["result"]
    return body


def _recovery_rows(response: Any) -> list[dict[str, Any]]:
    rows = _remote_data(response)
    envelope = rows if isinstance(rows, dict) else {}
    if envelope:
        rows = next((envelope[key] for key in ("items", "rows", "records", "list", "content") if key in envelope), None)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("恢复查询缺少有效记录列表")
    for evidence in (response, envelope):
        if isinstance(evidence, dict) and (
            evidence.get("hasNext") or evidence.get("has_next")
            or (evidence.get("total") is not None and int(evidence["total"]) != len(rows))
        ):
            raise ValueError("恢复查询返回不完整的记录列表")
    return rows


def _remote_id(body: Any, keys: Iterable[str]) -> str:
    value = _remote_data(body)
    if isinstance(value, dict):
        for key in keys:
            current = value.get(key)
            if current not in (None, ""):
                return str(current)
        return ""
    if value not in (None, "") and isinstance(value, (str, int)):
        return str(value)
    return ""


def _status_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _canonical_chip_code(value: Any) -> str:
    text = str(value or "").strip()
    compact = re.sub(r"[^A-Za-z0-9]+", "", text).upper()
    if compact in {
        "RK3566", "RK3568", "RK3576", "RK3578", "RK3588", "RK3588S",
        "BM1684", "BM1684X", "BM1688",
    }:
        return compact
    if compact == "MLU370S4":
        return "MLU370-S4"
    return text


def _artifact_target_identity(value: Any) -> str:
    target = str(value or "").strip().lower()
    if target in {"original", "training", "best", "last"}:
        return "training"
    return target


_DELIVERABLE_SUFFIXES: Dict[str, frozenset[str]] = {
    "onnx": frozenset({".onnx"}),
    "rockchip": frozenset({".rknn"}),
    "tensorrt": frozenset({".engine"}),
    "sophon": frozenset({".bmodel"}),
    "ascend": frozenset({".om"}),
    "cambricon": frozenset({".magicmind"}),
}


def _is_publishable_conversion_output(target: Any, path: Path) -> bool:
    """Exclude conversion intermediates/metadata from ChangLian weight registration."""
    normalized = str(target or "").strip().lower()
    candidate = Path(path)
    if candidate.name.lower() == "manifest.json":
        return False
    suffixes = _DELIVERABLE_SUFFIXES.get(normalized)
    if suffixes is None:
        # Preserve legacy multi-file targets (for example Paddle inference)
        # while still excluding the platform manifest metadata.
        return True
    return candidate.suffix.lower() in suffixes


class TargetMapping(BaseModel):
    local_vendor_id: str = ""
    compute_platform_id: str = ""
    chip_code: str = ""  # Legacy single-target compatibility only.
    chip_mappings: Dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


LEGACY_PUBLISH_ENDPOINTS = {
    "/algorithm-version/listByProduct/{productId}": "/internal/algorithm/algorithm-version/listByProduct/{productId}",
    "/algorithm-weight/listByVersion/{algoVersionId}": "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}",
}


def _canonical_publish_endpoint(value: Any, fallback: str) -> str:
    path = str(value or fallback).strip()
    if path and not path.startswith("/"):
        path = "/" + path
    return LEGACY_PUBLISH_ENDPOINTS.get(path, path)


class ExternalPublishConfigPayload(BaseModel):
    # Legacy request compatibility only. Values are migrated to
    # ModelArtifactConfig / StorageSource and are never persisted here.
    storage_source_id: str = ""
    public_base_url: str = ""
    publish_original_model: bool = True
    target_mappings: Dict[str, TargetMapping] = Field(default_factory=dict)
    expected_revision: Optional[int] = None
    expected_catalog_revision: Optional[int] = None
    replace_target_mappings: bool = False
    version_list_by_product: str = "/internal/algorithm/algorithm-version/listByProduct/{productId}"
    weight_list_by_version: str = "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}"


DEFAULT_PUBLISH_CONFIG: Dict[str, Any] = {
    "schema_version": PUBLICATION_SCHEMA_VERSION,
    "publish_original_model": True,
    "mapping_revision": 0,
    "mapping_history": [],
    "target_mappings": {key: {"compute_platform_id": "", "chip_code": "", "chip_mappings": {}, "enabled": True} for key in TARGET_KEYS},
    "version_list_by_product": "/internal/algorithm/algorithm-version/listByProduct/{productId}",
    "weight_list_by_version": "/internal/algorithm/algorithm-weight/listByVersion/{algoVersionId}",
    "updated_at": None,
}


_SCHEMA = """
CREATE TABLE IF NOT EXISTS external_version_publications (
    publication_key TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'CHANG_LIAN',
    project_id TEXT NOT NULL,
    algorithm_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    external_product_id TEXT NOT NULL,
    external_analysis_id TEXT NOT NULL DEFAULT '',
    version_name TEXT NOT NULL,
    version_no TEXT NOT NULL DEFAULT '',
    external_algo_version_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING',
    last_error TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    remote_checked_at TEXT,
    remote_check_error TEXT NOT NULL DEFAULT '',
    last_operation_id TEXT NOT NULL DEFAULT '',
    last_requested_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_external_publication_project_version
ON external_version_publications(project_id, algorithm_id, version_id);

CREATE TABLE IF NOT EXISTS external_model_artifacts (
    artifact_id TEXT PRIMARY KEY,
    publication_key TEXT NOT NULL,
    project_id TEXT NOT NULL,
    algorithm_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    target TEXT NOT NULL,
    file_name TEXT NOT NULL,
    source_path TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    compute_platform_id TEXT NOT NULL DEFAULT '',
    chip_code TEXT NOT NULL DEFAULT '',
    storage_source_id TEXT NOT NULL DEFAULT '',
    object_key TEXT NOT NULL DEFAULT '',
    public_url TEXT NOT NULL DEFAULT '',
    upload_status TEXT NOT NULL DEFAULT 'PENDING',
    external_weight_id TEXT NOT NULL DEFAULT '',
    sync_status TEXT NOT NULL DEFAULT 'PENDING',
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(publication_key) REFERENCES external_version_publications(publication_key) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_external_artifacts_publication
ON external_model_artifacts(publication_key, target, file_name);

CREATE TABLE IF NOT EXISTS external_artifact_publications (
    mapping_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    artifact_id TEXT NOT NULL,
    publication_key TEXT NOT NULL,
    external_weight_id TEXT NOT NULL DEFAULT '',
    compute_platform_id TEXT NOT NULL DEFAULT '',
    remote_chip_code TEXT NOT NULL DEFAULT '',
    sync_status TEXT NOT NULL DEFAULT 'PENDING',
    synced_payload_json TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    superseded_by_artifact_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(publication_key) REFERENCES external_version_publications(publication_key) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_external_artifact_publication_version
ON external_artifact_publications(publication_key, provider);
"""


class ExternalPublicationRepository:
    def __init__(self, data_dir: Path, *, read_only: bool = False):
        self.root = Path(data_dir) / "external_algorithm_publish"
        self.read_only = read_only
        self.config_path = self.root / "config.json"
        self.db_path = self.root / "publications.sqlite3"
        self.lock = FileLock(str(self.root / ".config.lock"), timeout=30)
        if read_only:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as database:
            database.executescript(_SCHEMA)
            self._migrate_schema(database)

    @staticmethod
    def _provider(value: Any = PROVIDER_CHANGLIAN) -> str:
        return str(value or PROVIDER_CHANGLIAN).strip().upper() or PROVIDER_CHANGLIAN

    @classmethod
    def _mapping_id(cls, provider: str, artifact_id: str) -> str:
        return hashlib.sha256(
            f"{cls._provider(provider)}:{str(artifact_id)}".encode("utf-8")
        ).hexdigest()[:32]

    @classmethod
    def _migrate_schema(cls, database: sqlite3.Connection) -> None:
        version_columns = {
            str(row["name"])
            for row in database.execute("PRAGMA table_info(external_version_publications)").fetchall()
        }
        if "provider" not in version_columns:
            database.execute(
                "ALTER TABLE external_version_publications ADD COLUMN provider TEXT NOT NULL DEFAULT 'CHANG_LIAN'"
            )
        if "version_no" not in version_columns:
            database.execute(
                "ALTER TABLE external_version_publications ADD COLUMN version_no TEXT NOT NULL DEFAULT ''"
            )
        if "remote_checked_at" not in version_columns:
            database.execute(
                "ALTER TABLE external_version_publications ADD COLUMN remote_checked_at TEXT"
            )
        if "remote_check_error" not in version_columns:
            database.execute(
                "ALTER TABLE external_version_publications ADD COLUMN remote_check_error TEXT NOT NULL DEFAULT ''"
            )
        artifact_publication_columns = {
            str(row["name"])
            for row in database.execute("PRAGMA table_info(external_artifact_publications)").fetchall()
        }
        if 'remote_metadata_json' not in artifact_publication_columns:
            database.execute("ALTER TABLE external_artifact_publications ADD COLUMN remote_metadata_json TEXT NOT NULL DEFAULT '{}'")
        if 'synced_payload_json' not in artifact_publication_columns:
            database.execute(
                "ALTER TABLE external_artifact_publications ADD COLUMN synced_payload_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "active" not in artifact_publication_columns:
            database.execute(
                "ALTER TABLE external_artifact_publications ADD COLUMN active INTEGER NOT NULL DEFAULT 1"
            )
        if "superseded_by_artifact_id" not in artifact_publication_columns:
            database.execute(
                "ALTER TABLE external_artifact_publications ADD COLUMN superseded_by_artifact_id TEXT NOT NULL DEFAULT ''"
            )
        database.execute(
            "UPDATE external_version_publications SET provider = ? WHERE TRIM(COALESCE(provider, '')) = ''",
            (PROVIDER_CHANGLIAN,),
        )

        # publication_key is an implementation identity too: include provider
        # so a second provider can never collide with the ChangLian outbox.
        key_rows = database.execute(
            "SELECT publication_key, provider, project_id, algorithm_id, version_id FROM external_version_publications"
        ).fetchall()
        database.execute("PRAGMA foreign_keys=OFF")
        try:
            database.execute("BEGIN IMMEDIATE")
            for row in key_rows:
                old_key = str(row["publication_key"])
                new_key = cls.publication_key(
                    str(row["project_id"]),
                    str(row["algorithm_id"]),
                    str(row["version_id"]),
                    provider=str(row["provider"] or PROVIDER_CHANGLIAN),
                )
                if new_key == old_key:
                    continue
                database.execute(
                    "UPDATE external_model_artifacts SET publication_key = ? WHERE publication_key = ?",
                    (new_key, old_key),
                )
                database.execute(
                    "UPDATE external_artifact_publications SET publication_key = ? WHERE publication_key = ?",
                    (new_key, old_key),
                )
                database.execute(
                    "UPDATE external_version_publications SET publication_key = ? WHERE publication_key = ?",
                    (new_key, old_key),
                )
            database.execute("COMMIT")
        except Exception:
            database.execute("ROLLBACK")
            raise
        finally:
            database.execute("PRAGMA foreign_keys=ON")

        database.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_external_version_publication_owner
            ON external_version_publications(provider, project_id, algorithm_id, version_id)
            """
        )
        database.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_external_artifact_publication_owner
            ON external_artifact_publications(provider, artifact_id)
            """
        )
        cls._backfill_legacy_artifact_mappings(database)
        # v4 fixes two locally over-strict ChangLian contracts. Re-arm only
        # failures whose durable error text proves they came from those old
        # checks; do not touch network/storage failures or UNKNOWN identities.
        database.execute(
            """
            UPDATE external_version_publications
            SET status='PENDING', last_error=''
            WHERE status IN ('FAILED', 'PARTIAL')
              AND (
                last_error LIKE '%新畅联权重发布字段不完整%'
                OR last_error LIKE '%本地算法版本身份不完整%'
                OR last_error LIKE '%缺少字段：chipCode%'
              )
            """
        )

    @classmethod
    def _backfill_legacy_artifact_mappings(cls, database: sqlite3.Connection) -> None:
        rows = database.execute(
            """
            SELECT legacy.*, COALESCE(version.provider, ?) AS provider
            FROM external_model_artifacts AS legacy
            JOIN external_version_publications AS version
              ON version.publication_key = legacy.publication_key
            """,
            (PROVIDER_CHANGLIAN,),
        ).fetchall()
        for row in rows:
            provider = cls._provider(row["provider"])
            artifact_id = str(row["artifact_id"])
            mapping_id = cls._mapping_id(provider, artifact_id)
            existing = database.execute(
                "SELECT * FROM external_artifact_publications WHERE provider = ? AND artifact_id = ?",
                (provider, artifact_id),
            ).fetchone()
            legacy_weight_id = str(row["external_weight_id"] or "")
            if existing is not None:
                current_weight_id = str(existing["external_weight_id"] or "")
                if current_weight_id and legacy_weight_id and current_weight_id != legacy_weight_id:
                    database.execute(
                        """
                        UPDATE external_artifact_publications
                        SET sync_status='UNKNOWN', last_error=?, updated_at=?
                        WHERE mapping_id=?
                        """,
                        (
                            "MIGRATION_CONFLICT: legacy external_weight_id="
                            f"{legacy_weight_id}; canonical external_weight_id={current_weight_id}",
                            utc_now(),
                            str(existing["mapping_id"]),
                        ),
                    )
                elif not current_weight_id and legacy_weight_id:
                    database.execute(
                        """
                        UPDATE external_artifact_publications
                        SET external_weight_id=?, sync_status=?, updated_at=?
                        WHERE mapping_id=?
                        """,
                        (
                            legacy_weight_id,
                            str(row["sync_status"] or "PENDING").upper(),
                            utc_now(),
                            str(existing["mapping_id"]),
                        ),
                    )
                continue
            database.execute(
                """
                INSERT INTO external_artifact_publications
                (mapping_id, provider, artifact_id, publication_key, external_weight_id,
                 compute_platform_id, remote_chip_code, sync_status, attempts,
                 last_error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    mapping_id, provider, artifact_id, str(row["publication_key"]), legacy_weight_id,
                    str(row["compute_platform_id"] or ""), _canonical_chip_code(row["chip_code"] or ""),
                    str(row["sync_status"] or "PENDING").upper(), str(row["last_error"] or ""),
                    str(row["created_at"] or utc_now()), str(row["updated_at"] or utc_now()),
                ),
            )

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            database = sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5, isolation_level=None)
            database.row_factory = sqlite3.Row
            return database
        database = sqlite3.connect(self.db_path, timeout=5, isolation_level=None)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA foreign_keys=ON")
        database.execute("PRAGMA busy_timeout=5000")
        return database

    def config(self) -> Dict[str, Any]:
        with self.lock:
            stored = _json_load(self.config_path, {})
        result = json.loads(json.dumps(DEFAULT_PUBLISH_CONFIG))
        if isinstance(stored, dict):
            result.update({key: value for key, value in stored.items() if key != "target_mappings"})
            # Provider paths are official contract, not user configuration.
            # Ignore both legacy and arbitrary stored overrides on read.
            result["version_list_by_product"] = ChangLianEndpoints.version_list_by_product
            result["weight_list_by_version"] = ChangLianEndpoints.weight_list_by_version
            mappings = result["target_mappings"]
            for key, value in (stored.get("target_mappings") or {}).items():
                if isinstance(value, dict):
                    mappings[str(key)] = {**mappings.get(str(key), {}), **value}
        # Training output delivery is mandatory: the original trained model is
        # always included in the ChangLian delivery chain.
        result["publish_original_model"] = True
        result.setdefault("target_mappings", {}).setdefault("original", {})["enabled"] = True
        return result

    def save_config(self, payload: ExternalPublishConfigPayload, *, validator=None) -> Dict[str, Any]:
        from .model_artifacts import conversion_catalog_fence
        with conversion_catalog_fence(self.root.parent):
            previous = self.config()
            if payload.expected_revision is not None and payload.expected_revision != int(previous.get("mapping_revision", 0)):
                raise PlatformError("EXTERNAL_MAPPING_REVISION_CONFLICT", "厂商映射已被其他操作更新", str(previous.get("mapping_revision", 0)), "请重新读取配置并核对草稿。", 409)
            if (payload.replace_target_mappings or any(key.startswith("vendor:") for key in payload.target_mappings)) and payload.expected_revision is None:
                raise PlatformError("EXTERNAL_MAPPING_REVISION_REQUIRED", "稳定ID映射保存需要revision", "", "请刷新厂商对应表后重试。", 409)
            body = payload.model_dump()
            for key in ("expected_revision", "expected_catalog_revision", "replace_target_mappings"):
                body.pop(key, None)
            # These fields are accepted only so old clients can trigger migration
            # in ExternalAlgorithmPublishService. This repository is not their
            # durable owner and must never write them into config.json again.
            body.pop("storage_source_id", None)
            body.pop("public_base_url", None)
            merged_mappings = {
                str(key): dict(value)
                for key, value in (previous.get("target_mappings") or {}).items()
                if isinstance(value, dict) and not payload.replace_target_mappings
            }
            for key, value in (body.get("target_mappings") or {}).items():
                item = dict(value or {})
                if not item.get("local_vendor_id"):
                    item.pop("local_vendor_id", None)
                merged_mappings[str(key)] = item
            body["target_mappings"] = merged_mappings
            body["schema_version"] = PUBLICATION_SCHEMA_VERSION
            body["publish_original_model"] = True
            mappings = body.setdefault("target_mappings", {})
            original = dict(mappings.get("original") or {})
            original["enabled"] = True
            mappings["original"] = original
            body["version_list_by_product"] = ChangLianEndpoints.version_list_by_product
            body["weight_list_by_version"] = ChangLianEndpoints.weight_list_by_version
            if validator is not None:
                validator(body, previous, payload.expected_catalog_revision)
            body["updated_at"] = utc_now()
            mapping_changed = (
                previous.get("target_mappings") != body.get("target_mappings")
            )
            body["mapping_revision"] = int(previous.get("mapping_revision", 0)) + int(mapping_changed)
            history = list(previous.get("mapping_history") or [])
            if mapping_changed:
                history.append({"revision": int(previous.get("mapping_revision", 0)), "saved_at": body["updated_at"], "target_mappings": previous.get("target_mappings") or {}})
            body["mapping_history"] = history[-10:]
            with self.lock:
                temp = self.config_path.with_suffix(".tmp")
                temp.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
                temp.replace(self.config_path)
            # Configuration-blocked publications are dormant until the canonical
            # publish mapping actually changes. Keep attempts as immutable audit truth.
            if mapping_changed:
                with closing(self._connect()) as database:
                    stamp = utc_now()
                    database.execute(
                        """
                        UPDATE external_version_publications
                        SET status='PENDING', last_error='', updated_at=?
                        WHERE status='BLOCKED_CONFIG'
                        """,
                        (stamp,),
                    )
                    database.execute(
                        """
                        UPDATE external_artifact_publications
                        SET sync_status='PENDING', last_error='', updated_at=?
                        WHERE sync_status='BLOCKED_CONFIG'
                        """,
                        (stamp,),
                    )
            return self.config()

    @classmethod
    def publication_key(
        cls,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> str:
        identity = cls._provider(provider)
        return hashlib.sha256(
            f"{identity}:{project_id}:{algorithm_id}:{version_id}".encode("utf-8")
        ).hexdigest()[:32]

    def publication(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> Dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute(
                """
                SELECT * FROM external_version_publications
                WHERE provider = ? AND project_id = ? AND algorithm_id = ? AND version_id = ?
                """,
                (self._provider(provider), str(project_id), str(algorithm_id), str(version_id)),
            ).fetchone()
        return dict(row) if row else None

    def publication_statuses(self, project_id: str) -> dict[tuple[str, str], str]:
        """Load project publication states in one read without receipt payloads."""
        with closing(self._connect()) as database:
            rows = database.execute(
                """SELECT algorithm_id, version_id, status
                   FROM external_version_publications WHERE provider=? AND project_id=?""",
                (self._provider(PROVIDER_CHANGLIAN), str(project_id)),
            ).fetchall()
        return {(str(row["algorithm_id"]), str(row["version_id"])): str(row["status"] or "PENDING")
                for row in rows}

    def _refuse_retired_version(
        self, project_id: str, algorithm_id: str, version_id: str,
    ) -> None:
        from .algorithm_repository import refuse_retired_version_mutation

        json_path = self.root.parent / "projects" / str(project_id) / "algorithms.json"
        refuse_retired_version_mutation(json_path, str(algorithm_id), str(version_id))

    def _retirement_store(self, project_id: str):
        from .algorithm_repository import open_retirement_mutation_store

        path = self.root.parent / "projects" / str(project_id) / "algorithms.json"
        return open_retirement_mutation_store(path)

    def _reserve_publication(
        self, project_id: str, algorithm_id: str, version_id: str, *, delivery: bool = False,
    ):
        """Protect a publication write with the authoritative version reservation."""
        store, scope = self._retirement_store(project_id)
        return store.reserve(
            **scope, algorithm_id=str(algorithm_id), version_id=str(version_id),
            writer="publication", kind="publication_delivery" if delivery else "publication",
            steps=["publication", f"version:{version_id}"], owner="publisher",
            ttl_seconds=3600 if delivery else 60,
        )

    @contextmanager
    def publication_delivery(self, project_id: str, algorithm_id: str, version_id: str):
        self._refuse_retired_version(project_id, algorithm_id, version_id)
        reservation = self._reserve_publication(project_id, algorithm_id, version_id, delivery=True)
        try:
            with model_delivery_reservation(self.root.parent, project_id, algorithm_id, version_id, reservation):
                yield reservation
        finally:
            store, scope = self._retirement_store(project_id)
            store.handoff_weight_recovery(**scope, reservation=reservation)

    @contextmanager
    def publication_reconciliation(self, project_id: str, algorithm_id: str, version_id: str):
        if self.publication(project_id, algorithm_id, version_id) is None:
            yield
            return
        with self.publication_delivery(project_id, algorithm_id, version_id) as reservation:
            yield
            self._complete_publication_reservation(
                project_id, algorithm_id, version_id, reservation, PROVIDER_CHANGLIAN,
            )

    def _complete_publication_reservation(
        self, project_id: str, algorithm_id: str, version_id: str, reservation, provider: str,
    ) -> None:
        from .version_retirement_store import issue_delivery_evidence

        if not reservation:
            return
        publication = self.publication(project_id, algorithm_id, version_id, provider=provider)
        if not publication or reservation["algorithm_id"] != algorithm_id:
            return
        store, scope = self._retirement_store(project_id)
        proof = {
            "verdict": "done", "natural_key": str(publication["publication_key"]),
            "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id,
        }
        store.complete_reservation(
            **scope,
            reservation_id=str(reservation["reservation_id"]),
            token=str(reservation["token"]),
            evidence=issue_delivery_evidence(reservation, {"publication": proof}),
        )

    def _refuse_retired_publication_key(self, publication_key: str) -> None:
        """Resolve a publication's version and refuse a retired identity."""
        owner = self._publication_scope(publication_key)
        if owner is not None:
            self._refuse_retired_version(*owner)

    def _publication_scope(self, publication_key: str):
        with closing(self._connect()) as database:
            owner = database.execute(
                "SELECT project_id, algorithm_id, version_id "
                "FROM external_version_publications WHERE publication_key=?",
                (str(publication_key),),
            ).fetchone()
        return tuple(owner) if owner is not None else None

    def _apply_publication_writeback(self, publication_key, write):
        scope = self._publication_scope(publication_key)
        if scope is None:
            return write()
        if model_delivery_is_reserved(self.root.parent, *scope):
            return apply_model_delivery_writeback(self.root.parent, *scope, write)
        with self.publication_reconciliation(*scope):
            return apply_model_delivery_writeback(self.root.parent, *scope, write)

    def ensure_publication(
        self,
        *,
        project_id: str,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
        provider: str = PROVIDER_CHANGLIAN,
    ) -> Dict[str, Any]:
        provider_id = self._provider(provider)
        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        self._refuse_retired_version(project_id, algorithm_id, version_id)
        existing = self.publication(
            project_id, algorithm_id, version_id, provider=provider_id,
        )
        key = str(existing.get("publication_key") or "") if existing else self.publication_key(
            project_id, algorithm_id, version_id, provider=provider_id,
        )
        # The trusted reservation is taken before the write, so an in-flight
        # retirement (PREPARED gate) refuses the publish instead of racing it.
        delivery = model_delivery_is_reserved(self.root.parent, project_id, algorithm_id, version_id)
        if delivery:
            return self._write_publication(project_id, algorithm, version, provider_id, key)
        reservation = self._reserve_publication(project_id, algorithm_id, version_id)
        with model_delivery_reservation(self.root.parent, project_id, algorithm_id, version_id, reservation):
            current = self._write_publication(project_id, algorithm, version, provider_id, key)
        if current.get("publication_key") == key:
            self._complete_publication_reservation(project_id, algorithm_id, version_id, reservation, provider_id)
        return current

    def _write_publication(self, project_id, algorithm, version, provider_id, key):
        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        observe = authorize_model_delivery_effect(
            self.root.parent, project_id, algorithm_id, version_id, "publication_index", key,
        )
        stamp = utc_now()
        legacy_remote_id = (
            str(version.get("external_algo_version_id") or "").strip()
            if provider_id == PROVIDER_CHANGLIAN else ""
        )
        legacy_status = (
            str(version.get("external_publish_status") or "PENDING").upper()
            if provider_id == PROVIDER_CHANGLIAN else "PENDING"
        )
        with closing(self._connect()) as database:
            database.execute(
                """
                INSERT INTO external_version_publications
                (publication_key, provider, project_id, algorithm_id, version_id,
                 external_product_id, external_analysis_id, version_name, version_no,
                 external_algo_version_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(publication_key) DO UPDATE SET
                    external_product_id=excluded.external_product_id,
                    external_analysis_id=excluded.external_analysis_id,
                    version_name=excluded.version_name,
                    version_no=excluded.version_no
                """,
                (
                    key, provider_id, project_id, algorithm_id, version_id,
                    str(algorithm.get("external_product_id") or ""), str(version.get("external_analysis_id") or ""),
                    str(version.get("version_name") or version.get("id") or ""),
                    str(version.get("version_no") or ""), legacy_remote_id, legacy_status, stamp, stamp,
                ),
            )
        current = self.publication(project_id, algorithm_id, version_id, provider=provider_id) or {}
        canonical_remote_id = str(current.get("external_algo_version_id") or "").strip()
        if legacy_remote_id and canonical_remote_id and legacy_remote_id != canonical_remote_id:
            current = self.patch_publication(
                str(current["publication_key"]),
                status="UNKNOWN",
                last_error=(
                    "MIGRATION_CONFLICT: algorithm_versions.external_algo_version_id="
                    f"{legacy_remote_id}; external_version_publications.external_algo_version_id={canonical_remote_id}"
                ),
            )
        elif legacy_remote_id and not canonical_remote_id:
            current = self.patch_publication(
                str(current["publication_key"]),
                external_algo_version_id=legacy_remote_id,
                status=legacy_status,
                last_error="",
            )
        if current.get("publication_key") == key:
            observe({"publication_key": key, "status": current["status"]})
        return current

    def delete_version(
        self,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> dict[str, int]:
        """Delete one provider publication and its version-owned mapping rows."""
        provider_id = self._provider(provider)
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            row = database.execute(
                """
                SELECT publication_key
                FROM external_version_publications
                WHERE provider = ? AND project_id = ?
                  AND algorithm_id = ? AND version_id = ?
                """,
                (
                    provider_id,
                    str(project_id),
                    str(algorithm_id),
                    str(version_id),
                ),
            ).fetchone()
            key = str(row["publication_key"]) if row is not None else ""
            artifact_count = 0
            mapping_count = 0
            if key:
                artifact_count = int(database.execute(
                    "SELECT COUNT(*) FROM external_model_artifacts WHERE publication_key=?",
                    (key,),
                ).fetchone()[0] or 0)
                mapping_count = int(database.execute(
                    "SELECT COUNT(*) FROM external_artifact_publications WHERE publication_key=?",
                    (key,),
                ).fetchone()[0] or 0)
                database.execute(
                    """
                    DELETE FROM external_version_publications
                    WHERE provider = ? AND project_id = ?
                      AND algorithm_id = ? AND version_id = ?
                    """,
                    (
                        provider_id,
                        str(project_id),
                        str(algorithm_id),
                        str(version_id),
                    ),
                )
            database.commit()
        return {
            "publications_deleted": 1 if key else 0,
            "legacy_artifacts_deleted": artifact_count,
            "artifact_mappings_deleted": mapping_count,
        }

    def delete_algorithm(
        self,
        project_id: str,
        algorithm_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> dict[str, int]:
        """Delete provider outbox/publication rows for one local algorithm."""
        provider_id = self._provider(provider)
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            publications = database.execute(
                """
                SELECT publication_key
                FROM external_version_publications
                WHERE provider = ? AND project_id = ? AND algorithm_id = ?
                """,
                (provider_id, str(project_id), str(algorithm_id)),
            ).fetchall()
            keys = [str(row["publication_key"]) for row in publications]
            artifact_count = 0
            mapping_count = 0
            for key in keys:
                artifact_count += int(database.execute(
                    "SELECT COUNT(*) FROM external_model_artifacts WHERE publication_key=?",
                    (key,),
                ).fetchone()[0] or 0)
                mapping_count += int(database.execute(
                    "SELECT COUNT(*) FROM external_artifact_publications WHERE publication_key=?",
                    (key,),
                ).fetchone()[0] or 0)
            database.execute(
                """
                DELETE FROM external_version_publications
                WHERE provider = ? AND project_id = ? AND algorithm_id = ?
                """,
                (provider_id, str(project_id), str(algorithm_id)),
            )
            database.commit()
        return {
            "publications_deleted": len(keys),
            "legacy_artifacts_deleted": artifact_count,
            "artifact_mappings_deleted": mapping_count,
        }

    def patch_publication(self, publication_key: str, **changes: Any) -> Dict[str, Any]:
        allowed = {
            "external_algo_version_id", "status", "last_error", "attempts",
            "updated_at", "published_at", "remote_checked_at", "remote_check_error",
            "last_operation_id", "last_requested_at",
        }
        values = {key: value for key, value in changes.items() if key in allowed}
        values.setdefault("updated_at", utc_now())
        if not values:
            raise ValueError("no publication changes")
        sql = "UPDATE external_version_publications SET " + ", ".join(f"{key} = ?" for key in values) + " WHERE publication_key = ?"

        def write():
            with closing(self._connect()) as database:
                database.execute(sql, (*values.values(), publication_key))
                row = database.execute("SELECT * FROM external_version_publications WHERE publication_key = ?", (publication_key,)).fetchone()
            if row is None:
                raise KeyError(publication_key)
            return dict(row)

        return self._apply_publication_writeback(publication_key, write)

    def legacy_artifact(self, artifact_id: str) -> Dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute("SELECT * FROM external_model_artifacts WHERE artifact_id = ?", (str(artifact_id),)).fetchone()
        return dict(row) if row else None

    def _bind_recovered_version(self, publication_key: str, external_id: str) -> None:
        """Bind the confirmed identity idempotently while the recovery fence is held."""
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            row = database.execute(
                "SELECT external_algo_version_id FROM external_version_publications WHERE publication_key=?",
                (publication_key,),
            ).fetchone()
            if row is None or row["external_algo_version_id"] not in ("", external_id):
                raise PlatformError("EXTERNAL_VERSION_RECOVERY_IDENTITY_CHANGED", "发布映射身份已变化", publication_key,
                                    "请核对原发布请求。", 409)
            if not row["external_algo_version_id"]:
                database.execute(
                    "UPDATE external_version_publications SET external_algo_version_id=?, status='VERSION_READY',"
                    " last_error='', updated_at=? WHERE publication_key=?",
                    (external_id, utc_now(), publication_key),
                )
            database.commit()

    def legacy_artifacts(self, publication_key: str = "") -> list[Dict[str, Any]]:
        with closing(self._connect()) as database:
            if publication_key:
                rows = database.execute(
                    "SELECT * FROM external_model_artifacts WHERE publication_key = ? ORDER BY target, file_name",
                    (publication_key,),
                ).fetchall()
            else:
                rows = database.execute(
                    "SELECT * FROM external_model_artifacts ORDER BY created_at, artifact_id"
                ).fetchall()
        return [dict(row) for row in rows]

    def retirement_legacy_object_candidates(self, project_id: str, algorithm_id: str, version_id: str,
                                            addresses: Iterable[tuple[str, str]]) -> dict[tuple[str, str], int]:
        """Aggregate historical storage links belonging to other versions."""
        wanted = sorted(set(addresses))
        if not wanted:
            return {}
        with closing(self._connect()) as database:
            rows = database.execute(
                """SELECT artifact.storage_source_id, artifact.object_key, COUNT(*) AS match_count
                     FROM external_model_artifacts AS artifact
                     JOIN json_each(?) AS wanted
                       ON artifact.storage_source_id=json_extract(wanted.value, '$[0]')
                      AND artifact.object_key=json_extract(wanted.value, '$[1]')
                    WHERE NOT (artifact.project_id=? AND artifact.algorithm_id=? AND artifact.version_id=?)
                    GROUP BY artifact.storage_source_id, artifact.object_key""",
                (json.dumps(wanted), project_id, algorithm_id, version_id),
            ).fetchall()
        return {(str(row["storage_source_id"]), str(row["object_key"])):int(row["match_count"]) for row in rows}

    def artifact_publication(
        self, artifact_id: str, *, provider: str = PROVIDER_CHANGLIAN,
    ) -> Dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute(
                """
                SELECT * FROM external_artifact_publications
                WHERE provider = ? AND artifact_id = ? AND active = 1
                """,
                (self._provider(provider), str(artifact_id)),
            ).fetchone()
        return dict(row) if row else None

    def artifact_publications(
        self, publication_key: str, *, provider: str = PROVIDER_CHANGLIAN, include_inactive: bool = False,
    ) -> list[Dict[str, Any]]:
        with closing(self._connect()) as database:
            rows = database.execute(
                """
                SELECT * FROM external_artifact_publications
                WHERE publication_key = ? AND provider = ? AND (active = 1 OR ?)
                ORDER BY artifact_id
                """,
                (str(publication_key), self._provider(provider), bool(include_inactive)),
            ).fetchall()
        return [dict(row) for row in rows]

    def ensure_artifact_publication(
        self,
        publication_key: str,
        artifact: Mapping[str, Any],
        mapping: Mapping[str, Any],
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> Dict[str, Any]:
        provider_id = self._provider(provider)
        artifact_id = str(artifact["artifact_id"])
        with closing(self._connect()) as database:
            owner = database.execute(
                "SELECT project_id, algorithm_id, version_id "
                "FROM external_version_publications WHERE publication_key=?",
                (str(publication_key),),
            ).fetchone()
        if owner is not None:
            self._refuse_retired_version(
                owner["project_id"], owner["algorithm_id"], owner["version_id"],
            )
        existing = self.artifact_publication(artifact_id, provider=provider_id)
        compute_platform_id = str(mapping.get("compute_platform_id") or "").strip()
        if (
            existing and str(existing.get("external_weight_id") or "")
            and str(existing.get("compute_platform_id") or "") != compute_platform_id
        ):
            raise PlatformError(
                "EXTERNAL_WEIGHT_PLATFORM_REMAP_REVIEW_REQUIRED",
                "已有远端权重不能随新的芯片字典静默改挂",
                f"artifact_id={artifact_id}",
                "请核对已有 weightId 的归属，必要时执行单独的远端权重迁移流程。",
                409,
            )
        # Persist the provider-facing value separately from the local artifact
        # identity. Existing per-target config supplies non-chip formats while
        # RKNN artifacts retain their explicit generated chip identity.
        remote_chip_code = _canonical_chip_code(
            artifact.get("chip_code") or mapping.get("chip_code") or ""
        )
        stamp = utc_now()
        with closing(self._connect()) as database:
            database.execute(
                """
                INSERT INTO external_artifact_publications
                (mapping_id, provider, artifact_id, publication_key, compute_platform_id,
                 remote_chip_code, sync_status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                ON CONFLICT(provider, artifact_id) DO UPDATE SET
                    publication_key=excluded.publication_key,
                    compute_platform_id=excluded.compute_platform_id,
                    remote_chip_code=excluded.remote_chip_code,
                    updated_at=excluded.updated_at
                """,
                (
                    self._mapping_id(provider_id, artifact_id), provider_id, artifact_id,
                    str(publication_key), compute_platform_id, remote_chip_code, stamp, stamp,
                ),
            )
        current = self.artifact_publication(artifact_id, provider=provider_id) or {}
        if existing and str(existing.get("external_weight_id") or "") and (
            str(existing.get("compute_platform_id") or "") != compute_platform_id
            or _canonical_chip_code(existing.get("remote_chip_code") or "") != remote_chip_code
        ):
            current = self.patch_artifact_publication(
                artifact_id, provider=provider_id, sync_status="PENDING", last_error="",
            )
        return current

    def patch_artifact_publication(
        self,
        artifact_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
        **changes: Any,
    ) -> Dict[str, Any]:
        allowed = {
            "external_weight_id", "compute_platform_id", "remote_chip_code",
            "sync_status", "attempts", "last_error", "updated_at", "synced_payload_json", "remote_metadata_json",
        }
        values = {key: value for key, value in changes.items() if key in allowed}
        values.setdefault("updated_at", utc_now())
        sql = (
            "UPDATE external_artifact_publications SET "
            + ", ".join(f"{key} = ?" for key in values)
            + " WHERE provider = ? AND artifact_id = ?"
        )
        row = self.artifact_publication(artifact_id, provider=provider)
        if row is None:
            raise KeyError(artifact_id)

        def write():
            with closing(self._connect()) as database:
                database.execute(sql, (*values.values(), self._provider(provider), str(artifact_id)))
            return self.artifact_publication(artifact_id, provider=provider)

        return self._apply_publication_writeback(row["publication_key"], write)

    def confirm_weight_publication(self, artifact_id, weight_id, payload, observation, *, previous_artifact_ids=()):
        """Commit one active owner only after remote readback; retain historical receipts."""
        with closing(self._connect()) as database:
            owner_row = database.execute(
                "SELECT publication_key FROM external_artifact_publications"
                " WHERE provider=? AND artifact_id=? AND active=1",
                (PROVIDER_CHANGLIAN, str(artifact_id)),
            ).fetchone()
        if owner_row is not None:
            return self._apply_publication_writeback(
                owner_row["publication_key"],
                lambda: self._write_confirmed_weight(artifact_id, weight_id, payload, observation, previous_artifact_ids),
            )
        raise KeyError(artifact_id)

    def _write_confirmed_weight(self, artifact_id, weight_id, payload, observation, previous_artifact_ids):
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            current=database.execute("SELECT * FROM external_artifact_publications WHERE provider=? AND artifact_id=? AND active=1",
                                     (PROVIDER_CHANGLIAN,str(artifact_id))).fetchone()
            if current is None: raise KeyError(artifact_id)
            owners=database.execute("SELECT * FROM external_artifact_publications WHERE provider=? AND publication_key=? AND external_weight_id=? AND active=1 AND artifact_id<>?",
                                    (PROVIDER_CHANGLIAN,current["publication_key"],str(weight_id),str(artifact_id))).fetchall()
            if any(r["artifact_id"] not in previous_artifact_ids for r in owners):
                raise PlatformError("EXTERNAL_WEIGHT_OWNER_CONFLICT","远端Weight存在未核验活动Owner",str(weight_id),"保留所有历史，禁止认领或合并。",409)
            historical=database.execute("SELECT * FROM external_artifact_publications WHERE provider=? AND publication_key=? AND active=1 AND artifact_id<>?",
                                        (PROVIDER_CHANGLIAN,current["publication_key"],str(artifact_id))).fetchall()
            for owner in historical:
                if owner["artifact_id"] not in previous_artifact_ids: continue
                database.execute("UPDATE external_artifact_publications SET active=0,superseded_by_artifact_id=?,updated_at=? WHERE mapping_id=?",
                                 (str(artifact_id),utc_now(),owner["mapping_id"]))
            database.execute("UPDATE external_artifact_publications SET external_weight_id=?,compute_platform_id=?,remote_chip_code=?,sync_status='SYNCED',last_error='',synced_payload_json=?,remote_metadata_json=?,updated_at=? WHERE mapping_id=?",
                (str(weight_id),str(payload["computePlatformId"]),str(payload.get("chipCode") or ""),json.dumps(dict(payload),ensure_ascii=False,sort_keys=True),json.dumps(observation,ensure_ascii=False),utc_now(),current["mapping_id"]))
            database.commit()
        return self.artifact_publication(artifact_id)

    def rebind_artifact_publication(
        self,
        legacy_artifact_id: str,
        canonical_artifact_id: str,
        *,
        provider: str = PROVIDER_CHANGLIAN,
    ) -> Dict[str, Any] | None:
        provider_id = self._provider(provider)
        old_id = str(legacy_artifact_id)
        new_id = str(canonical_artifact_id)
        if old_id == new_id:
            return self.artifact_publication(new_id, provider=provider_id)
        source = self.artifact_publication(old_id, provider=provider_id)
        if source is None:
            return self.artifact_publication(new_id, provider=provider_id)
        return self._apply_publication_writeback(
            source["publication_key"], lambda: self._rebind_artifact_publication(source, old_id, new_id, provider_id),
        )

    def _rebind_artifact_publication(self, source, old_id, new_id, provider_id):
        target = self.artifact_publication(new_id, provider=provider_id)
        if target is not None and target["publication_key"] != source["publication_key"]:
            raise PlatformError("EXTERNAL_WEIGHT_OWNER_CONFLICT", "权重映射不能跨版本重绑", new_id,
                                "请核对原权重与目标制品的版本身份。", 409)
        stamp = utc_now()
        with closing(self._connect()) as database:
            if target is None:
                database.execute(
                    """
                    UPDATE external_artifact_publications
                    SET mapping_id=?, artifact_id=?, updated_at=?
                    WHERE provider=? AND artifact_id=?
                    """,
                    (
                        self._mapping_id(provider_id, new_id), new_id, stamp,
                        provider_id, old_id,
                    ),
                )
            else:
                source_weight = str(source.get("external_weight_id") or "")
                target_weight = str(target.get("external_weight_id") or "")
                conflict = bool(source_weight and target_weight and source_weight != target_weight)
                merged_weight = target_weight or source_weight
                merged_status = "UNKNOWN" if conflict else str(
                    target.get("sync_status") or source.get("sync_status") or "PENDING"
                ).upper()
                merged_error = (
                    "MIGRATION_CONFLICT: legacy artifact alias external_weight_id="
                    f"{source_weight}; canonical artifact external_weight_id={target_weight}"
                    if conflict else str(target.get("last_error") or source.get("last_error") or "")
                )
                database.execute(
                    """
                    UPDATE external_artifact_publications
                    SET external_weight_id=?, sync_status=?, last_error=?,
                        attempts=?, updated_at=?
                    WHERE mapping_id=?
                    """,
                    (
                        merged_weight, merged_status, merged_error,
                        max(int(source.get("attempts") or 0), int(target.get("attempts") or 0)),
                        stamp, str(target["mapping_id"]),
                    ),
                )
                # Preserve the migrated row as inactive history. Runtime reads
                # only active mappings, so there is one executable owner while
                # audit evidence is never deleted.
                database.execute(
                    """
                    UPDATE external_artifact_publications
                    SET active=0, superseded_by_artifact_id=?, updated_at=?
                    WHERE mapping_id=?
                    """,
                    (new_id, stamp, str(source["mapping_id"])),
                )
        return self.artifact_publication(new_id, provider=provider_id)

    def upsert_artifact(self, publication_key: str, discovered: Mapping[str, Any], mapping: Mapping[str, Any]) -> Dict[str, Any]:
        raise PlatformError(
            "LEGACY_EXTERNAL_ARTIFACT_STORE_FROZEN",
            "旧外部模型制品表已冻结",
            "external_model_artifacts 仅作为迁移来源，禁止新写入。",
            "请将文件事实写入 ModelArtifactRepository，并将 provider-specific Weight 映射写入 external_artifact_publications。",
            409,
        )

    def patch_artifact(self, artifact_id: str, **changes: Any) -> Dict[str, Any]:
        raise PlatformError(
            "LEGACY_EXTERNAL_ARTIFACT_STORE_FROZEN",
            "旧外部模型制品表已冻结",
            "external_model_artifacts 仅作为迁移来源，禁止更新。",
            "请使用 ModelArtifactRepository 或 external_artifact_publications 的正式 owner。",
            409,
        )

    def auto_retry_due(self, publication: Mapping[str, Any]) -> bool:
        status = str(publication.get("status") or "PENDING").upper()
        if status in {"PUBLISHED", "UNKNOWN", "BLOCKED_CONFIG"}:
            return False
        if status not in {"FAILED", "PARTIAL"}:
            return True
        last = _status_time(str(publication.get("updated_at") or ""))
        return not last or (datetime.now(timezone.utc) - last).total_seconds() >= DEFAULT_AUTO_PUBLISH_RETRY_SECONDS

    def remote_reconcile_due(
        self,
        publication: Mapping[str, Any],
        *,
        now: datetime | None = None,
    ) -> bool:
        if (
            str(publication.get("status") or "").upper() not in {"PUBLISHED","PARTIAL","UNKNOWN"}
            or not str(publication.get("external_algo_version_id") or "").strip()
        ):
            return False
        if str(publication.get("status") or "").upper()!="PUBLISHED" and not any(str(r.get("sync_status") or "").upper()=="UNKNOWN" for r in self.artifact_publications(str(publication.get("publication_key") or ""))):
            return False
        current = now or datetime.now(timezone.utc)
        last = _status_time(str(publication.get("remote_checked_at") or ""))
        if last is None:
            return True
        interval = (
            DEFAULT_REMOTE_RECONCILE_RETRY_SECONDS
            if str(publication.get("remote_check_error") or "").strip() or str(publication.get("status") or "").upper()!="PUBLISHED"
            else DEFAULT_REMOTE_RECONCILE_SECONDS
        )
        return (current - last).total_seconds() >= interval


class PublishingChangLianClient(ChangLianClient):
    """Publishing facade pinned to the official ChangLian version/weight contracts."""

    def create_algorithm_version(self, payload: Mapping[str, Any]) -> Any:
        return self.version_create(payload)

    def list_product_versions(self, product_id: Any) -> Any:
        return self.version_list_by_product(product_id)

    def list_analysis_versions(self, analysis_id: Any) -> Any:
        return self.version_list_by_analysis(analysis_id)

    def create_weight(self, payload: Mapping[str, Any]) -> Any:
        return self.weight_create(payload)

    def edit_weight(self, payload: Mapping[str, Any]) -> Any:
        return self.weight_edit(payload)

    def list_version_weights(self, algo_version_id: Any) -> Any:
        return self.weight_list_by_version(algo_version_id)


def weight_recovery_plan(artifact, peers, target_compute_platform_id="", *, remote_rows=None, external_version_id=""):
    """Read-only review projection; it never authorizes a provider write."""
    target = str(artifact.get("target") or "")
    chip = _canonical_chip_code(artifact.get("remote_chip_code") or artifact.get("chip_code") or "")
    owners = [r for r in peers if r.get("external_weight_id") and r.get("active",1)
              and r.get("target")==target
              and (r.get("algorithm_id"),r.get("version_id"))==(artifact.get("algorithm_id"),artifact.get("version_id"))
              and _canonical_chip_code(r.get("remote_chip_code") or r.get("chip_code") or "")==chip]
    old = next((r for r in owners if r.get("artifact_id")==artifact.get("artifact_id")), None)
    old = old or (owners[0] if len(owners)==1 else {})
    replacement = bool(old and old.get("sha256")!=artifact.get("sha256"))
    remap = bool(old and target_compute_platform_id and str(old.get("compute_platform_id"))!=str(target_compute_platform_id))
    unknown = str(artifact.get("sync_status") or "").upper()=="UNKNOWN"
    review = remap or len({str(r["external_weight_id"]) for r in owners})>1
    plan = {
        "review_required": review,
        "suggested_operation": "REVIEW_MULTIPLE_OWNERS" if len(owners)>1 else "AUTO_EDIT_AFTER_IDENTITY_CHECK" if replacement else "REVIEW_PLATFORM_MIGRATION" if remap else "READ_ONLY_RECOVERY" if unknown else "NONE",
        "algorithm_id": artifact.get("algorithm_id"), "version_id": artifact.get("version_id"),
        "artifact_id": artifact.get("artifact_id"), "target":target, "chip_code":chip,
        "old_artifact_id": old.get("artifact_id"), "old_weight_id": old.get("external_weight_id"),
        "old_compute_platform_id": old.get("compute_platform_id"), "target_compute_platform_id":target_compute_platform_id,
        "old_file_path": old.get("public_url"), "new_file_path": artifact.get("public_url"),
        "old_sha256": old.get("sha256"), "new_sha256": artifact.get("sha256"),
        "remote_identity_status":"NOT_VERIFIED", "replacement_contract_status":"OPENAPI_FIELDS_CONFIRMED",
        "automatic_write_allowed":False,
        "reason":"已有Weight算力分类发生变化，须独立核验迁移" if remap else "多个活动Weight身份冲突，停止写入并核对" if review else "",
        "risk":"不得按同名合并或覆盖旧SYNCED；需核对原ID、版本、分类、芯片、filePath及SHA",
        "rollback":"未执行远端写入；后续迁移须保留旧payload，结果未知先读回，禁止盲目回写",
        "old_conversion_job_id":old.get("conversion_job_id"),"new_conversion_job_id":artifact.get("conversion_job_id"),
        "old_conversion_metadata":old.get("metadata") or {},"new_conversion_metadata":artifact.get("metadata") or {},
        "platform_relation_status":"NOT_VERIFIED",
    }
    if remote_rows is not None and old.get("external_weight_id"):
        found=[r for r in remote_rows if ExternalAlgorithmPublishService._remote_weight_id(r)==str(old["external_weight_id"])]
        remote=found[0] if len(found)==1 else {}
        matches=bool(remote and external_version_id and str(remote.get("algoVersionId") or "")==str(external_version_id)
                     and str(remote.get("computePlatformId") or "")==str(old.get("compute_platform_id") or "")
                     and _canonical_chip_code(remote.get("chipCode"))==chip
                     and str(remote.get("fileName") or "")==str(old.get("file_name") or "")
                     and bool(remote.get("filePath")) and str(remote["filePath"])==str(old.get("public_url") or "")
                     and (not remote.get("fileSha256") or str(remote["fileSha256"]).lower()==str(old.get("sha256") or "").lower()))
        plan["remote_identity_status"]="MATCHED_READ_ONLY" if matches else "MISMATCH_OR_AMBIGUOUS"
        plan["remote_observation"]=remote
    return plan


class WeightArtifactSelection(BaseModel):
    artifact_id: str
    sha256: str
    expected_selection: str = ""


class ExternalAlgorithmPublishService:
    def __init__(
        self,
        *,
        data_dir: Path,
        project_dir: Callable[[str], Path],
        algorithms_file: Callable[[str], Path],
        external_secret_store_factory: Callable[[], Any],
        storage_sources_factory: Callable[[], StorageSourceRepository],
        storage_credentials_factory: Callable[[], SecretCredentialStore],
        client_factory: Callable[..., PublishingChangLianClient] = PublishingChangLianClient,
        artifact_url_probe: Callable[[str], None] | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.project_dir = project_dir
        self.algorithms_file = algorithms_file
        self.external_secret_store_factory = external_secret_store_factory
        self.storage_sources_factory = storage_sources_factory
        self.storage_credentials_factory = storage_credentials_factory
        self.client_factory = client_factory
        self.artifact_url_probe = artifact_url_probe or _probe_artifact_public_url
        self.repository = ExternalPublicationRepository(self.data_dir)
        self.external_repository = ExternalPlatformRepository(self.data_dir)
        self.audit = IntegrationAuditRepository(self.data_dir)
        self.model_assets = ModelArtifactService(
            data_dir=self.data_dir, project_dir=self.project_dir, algorithms_file=self.algorithms_file,
            storage_sources_factory=self.storage_sources_factory,
            storage_credentials_factory=self.storage_credentials_factory,
        )
        self._migrate_legacy_artifact_truth()
        legacy_publish = self.repository.config()
        self._migrate_legacy_storage_binding(
            str(legacy_publish.get("storage_source_id") or ""),
            str(legacy_publish.get("public_base_url") or ""),
        )

    def _migrate_legacy_storage_binding(self, legacy_source_id: str, legacy_public_url: str) -> None:
        """Move legacy publish delivery settings to their durable owners once."""
        asset_config = self.model_assets.repository.config()
        current_source_id = str(asset_config.get("storage_source_id") or "").strip()
        selected_source_id = current_source_id or str(legacy_source_id or "").strip()
        if selected_source_id and not current_source_id:
            self.model_assets.save_config(ModelArtifactConfigPayload(
                storage_source_id=selected_source_id,
                root_prefix=str(asset_config.get("root_prefix") or "changlian-ai/artifacts/"),
                auto_upload_enabled=bool(asset_config.get("auto_upload_enabled", True)),
            ))
        public_base_url = str(legacy_public_url or "").strip().rstrip("/")
        if not selected_source_id or not public_base_url:
            return
        sources = self.storage_sources_factory()
        source = sources.get(selected_source_id)
        if source is None or str(source.config.get("public_base_url") or "").strip():
            return
        sources.update(selected_source_id, {
            "config": {**source.config, "public_base_url": public_base_url},
        })

    def _migrate_legacy_artifact_truth(self) -> None:
        """Backfill file/storage facts once without reviving the legacy writer."""
        for legacy in self.repository.legacy_artifacts():
            artifact_id = str(legacy.get("artifact_id") or "")
            if not artifact_id:
                continue
            canonical = self.model_assets.repository.get(artifact_id)
            digest = str(legacy.get("source_sha256") or "").strip().lower()
            local_chip = (
                str(legacy.get("chip_code") or "").strip().lower()
                if str(legacy.get("target") or "").strip().lower() in {"rockchip", "rknn"}
                else ""
            )
            expected = {
                "project_id": str(legacy.get("project_id") or ""),
                "algorithm_id": str(legacy.get("algorithm_id") or ""),
                "version_id": str(legacy.get("version_id") or ""),
                "target": str(legacy.get("target") or "unknown"),
                "file_name": str(legacy.get("file_name") or "model.bin"),
                "source_path": str(legacy.get("source_path") or ""),
                "sha256": digest,
                "size_bytes": int(legacy.get("size_bytes") or 0),
            }
            legacy_storage_status = str(
                legacy.get("upload_status") or "PENDING"
            ).upper()
            if legacy_storage_status == "UPLOADING":
                legacy_storage_status = "PENDING"
            legacy_storage = {
                "storage_source_id": str(legacy.get("storage_source_id") or ""),
                "object_key": str(legacy.get("object_key") or ""),
                "public_url": str(legacy.get("public_url") or ""),
                "storage_status": legacy_storage_status,
                "uploaded_at": (
                    str(legacy.get("updated_at") or "") or None
                    if legacy_storage_status == "UPLOADED"
                    else None
                ),
            }
            if canonical is not None:
                conflicts = [
                    field for field in (
                        "project_id", "algorithm_id", "version_id", "target",
                        "file_name", "sha256", "size_bytes",
                    )
                    if str(canonical.get(field) or "") != str(expected[field] or "")
                ]
                if conflicts:
                    mapping = self.repository.artifact_publication(
                        artifact_id, provider=PROVIDER_CHANGLIAN,
                    )
                    if mapping:
                        self.repository.patch_artifact_publication(
                            artifact_id,
                            provider=PROVIDER_CHANGLIAN,
                            sync_status="UNKNOWN",
                            last_error=(
                                "ARTIFACT_MIGRATION_CONFLICT: canonical and legacy file truth differ: "
                                + ", ".join(conflicts)
                            ),
                        )
                    continue

                storage_conflicts: list[str] = []
                storage_changes: Dict[str, Any] = {}
                for field in ("storage_source_id", "object_key", "public_url"):
                    canonical_value = str(canonical.get(field) or "").strip()
                    legacy_value = str(legacy_storage.get(field) or "").strip()
                    if not legacy_value:
                        continue
                    if not canonical_value:
                        storage_changes[field] = legacy_value
                    elif canonical_value != legacy_value:
                        storage_conflicts.append(field)

                canonical_status = str(
                    canonical.get("storage_status") or "PENDING"
                ).upper()
                if legacy_storage_status not in {"", "PENDING"}:
                    if canonical_status in {"", "PENDING"}:
                        storage_changes["storage_status"] = legacy_storage_status
                        if legacy_storage_status == "UPLOADED":
                            storage_changes["storage_error"] = ""
                    elif canonical_status != legacy_storage_status:
                        storage_conflicts.append("storage_status")

                legacy_uploaded_at = str(legacy_storage.get("uploaded_at") or "")
                canonical_uploaded_at = str(canonical.get("uploaded_at") or "")
                if legacy_uploaded_at:
                    if not canonical_uploaded_at:
                        storage_changes["uploaded_at"] = legacy_uploaded_at
                    elif canonical_uploaded_at != legacy_uploaded_at:
                        storage_conflicts.append("uploaded_at")

                if storage_conflicts:
                    mapping = self.repository.artifact_publication(
                        artifact_id, provider=PROVIDER_CHANGLIAN,
                    )
                    if mapping:
                        self.repository.patch_artifact_publication(
                            artifact_id,
                            provider=PROVIDER_CHANGLIAN,
                            sync_status="UNKNOWN",
                            last_error=(
                                "ARTIFACT_STORAGE_MIGRATION_CONFLICT: canonical and legacy "
                                "storage truth differ: " + ", ".join(storage_conflicts)
                            ),
                        )
                    continue
                if storage_changes:
                    self.model_assets.repository.patch(
                        artifact_id,
                        **storage_changes,
                    )
                continue
            created = self.model_assets.repository.upsert({
                "artifact_id": artifact_id,
                "project_id": expected["project_id"],
                "algorithm_id": expected["algorithm_id"],
                "version_id": expected["version_id"],
                "artifact_kind": "original" if expected["target"] == "original" else "conversion",
                "target": expected["target"],
                "chip_code": local_chip,
                "conversion_job_id": "",
                "file_name": expected["file_name"],
                "source_path": expected["source_path"],
                "sha256": expected["sha256"],
                "size_bytes": expected["size_bytes"],
                "metadata": {"migrated_from": "external_model_artifacts"},
            })
            canonical_artifact_id = str(created["artifact_id"])
            if canonical_artifact_id != artifact_id:
                self.repository.rebind_artifact_publication(
                    artifact_id,
                    canonical_artifact_id,
                    provider=PROVIDER_CHANGLIAN,
                )
            self.model_assets.repository.patch(
                canonical_artifact_id,
                storage_source_id=legacy_storage["storage_source_id"],
                object_key=legacy_storage["object_key"],
                public_url=legacy_storage["public_url"],
                storage_status=legacy_storage["storage_status"],
                storage_error=str(legacy.get("last_error") or "") if legacy_storage_status == "FAILED" else "",
                uploaded_at=legacy_storage["uploaded_at"],
            )

    def _version_publication(
        self,
        project_id: str,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
        *,
        create: bool,
    ) -> Dict[str, Any] | None:
        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        current = self.repository.publication(
            project_id, algorithm_id, version_id, provider=PROVIDER_CHANGLIAN,
        )
        has_legacy_truth = bool(
            str(version.get("external_algo_version_id") or "").strip()
            or str(version.get("external_publish_status") or "").strip()
        )
        if current is None and not create and not has_legacy_truth:
            return None
        return self.repository.ensure_publication(
            provider=PROVIDER_CHANGLIAN,
            project_id=project_id,
            algorithm=algorithm,
            version=version,
        )

    @staticmethod
    def _assert_publication_reconciled(publication: Mapping[str, Any]) -> None:
        error = str(publication.get("last_error") or "")
        if str(publication.get("status") or "").upper() == "UNKNOWN" and "MIGRATION_CONFLICT" in error:
            raise PlatformError(
                "EXTERNAL_PUBLICATION_RECONCILIATION_REQUIRED",
                "外部发布身份存在迁移冲突",
                error,
                "请人工核对旧算法版本字段与 provider publication 映射；冲突解决前平台不会创建或删除远端版本。",
                409,
            )

    def _delivery_key(self, artifact):
        target = str(artifact.get("target") or "")
        base = target + ":" + _canonical_chip_code(artifact.get("chip_code"))
        if target in {"original", "onnx", "paddle_inference"}:
            return base
        metadata = artifact.get("model_metadata") or artifact.get("metadata") or {}
        vendor, chip = metadata.get("local_vendor_id"), metadata.get("local_chip_id")
        if not vendor or not chip:
            catalog = self._mapping_catalog()
            vendors = {row["id"]: row for row in catalog["vendors"]}
            matches = [row for row in catalog["chips"] if vendors[row["vendor_id"]].get("adapter") == target and local_chip_key(row.get("sdk_code")) == local_chip_key(artifact.get("chip_code"))]
            if len(matches) == 1 and (not vendor or vendor == matches[0]["vendor_id"]) and (not chip or chip == matches[0]["id"]):
                vendor, chip = matches[0]["vendor_id"], matches[0]["id"]
        return base + "|vendor:" + str(vendor) + "|chip:" + str(chip) if vendor and chip else base

    def _delivery_selection(self, version, artifact):
        selections = version.get("external_publish_artifact_selection") or {}
        key = self._delivery_key(artifact)
        if key in selections: return selections[key]
        legacy = str(artifact.get("target") or "") + ":" + _canonical_chip_code(artifact.get("chip_code"))
        selected = selections.get(legacy) or {}
        if key == legacy or not selected: return selected
        owner = self.model_assets.repository.get(str(selected.get("artifact_id") or "")) or {}
        if owner.get("sha256") == selected.get("sha256") and self._delivery_key(owner) == key:
            return selected
        return {"error": "旧交付选择缺少唯一的本地厂商/芯片归属", "code": "EXTERNAL_DELIVERY_IDENTITY_REVIEW_REQUIRED"}

    def _automatic_delivery_choices(self, version, candidates):
        choices={}
        groups={}
        for row in candidates:
            if row.get("target")!="original": groups.setdefault(self._delivery_key(row),[]).append(row)
        for key,rows in groups.items():
            unique={r["sha256"]:r for r in rows}
            ranked=[(conversion_completion_rank(r.get("model_metadata") or r.get("metadata") or {},r.get("conversion_job_id"),r["sha256"]),r) for r in unique.values()]
            previous=self._delivery_selection(version,rows[0])
            if previous.get("error"):
                choices[key] = previous
                continue
            if any(rank is None for rank,_ in ranked):
                choices[key]={"error":"缺少带时区的可信转换完成时间，无法自动确定当前成果","code":"EXTERNAL_WEIGHT_COMPLETION_UNCONFIRMED"}
                continue
            rank,winner=max(ranked,key=lambda pair:pair[0])
            meta=winner.get("model_metadata") or winner.get("metadata") or {}
            stored=self.model_assets.repository.get(winner["artifact_id"]) or {}
            known=stored.get("storage_status")=="UPLOADED" and stored.get("conversion_job_id")==winner.get("conversion_job_id") and stored.get("sha256")==winner["sha256"]
            if (meta.get("manifest_metadata_error")
                    or (meta.get("remote_job_id") and not meta.get("conversion_identity_verified"))
                    or (not meta.get("conversion_identity_verified") and not known)):
                choices[key]={"error":"当前成果缺少与任务匹配的Manifest或输出SHA/大小证据","code":"EXTERNAL_WEIGHT_CONVERSION_IDENTITY_UNCONFIRMED"}
                continue
            selection={"artifact_id":winner["artifact_id"],"sha256":winner["sha256"],"conversion_job_id":winner.get("conversion_job_id"),
                       "completed_at":(winner.get("model_metadata") or winner.get("metadata") or {}).get("finished_at"),"order":list(rank) if rank else None,"source":"AUTOMATIC"}
            old_order=previous.get("order") if previous.get("source")=="AUTOMATIC" else None
            if old_order and (rank is None or tuple(old_order)>rank): selection=dict(previous)
            choices[key]=selection
        return choices

    def _record_automatic_delivery(self, project_id, algorithm_id, version_id, artifact, selection):
        _,version=self._algorithm_version(project_id,algorithm_id,version_id)
        selections=dict(version.get("external_publish_artifact_selection") or {})
        key=self._delivery_key(artifact);previous=self._delivery_selection(version,artifact)
        if previous==selection: return
        if previous.get("source")=="AUTOMATIC" and previous.get("order") and (not selection.get("order") or tuple(previous["order"])>tuple(selection["order"])):
            raise PlatformError("EXTERNAL_WEIGHT_STALE_COMPLETION","迟到成果不能覆盖较新交付",artifact["artifact_id"],"已有最新交付保持。",409)
        history=list(version.get("external_publish_selection_history") or [])
        history.append({"key":key,"before":previous,"after":selection,"recorded_at":utc_now()})
        selections[key]=dict(selection)
        update_algorithm_version(self.algorithms_file(project_id),algorithm_id,version_id,
            {"external_publish_artifact_selection":selections,"external_publish_selection_history":history},now=utc_now())

    def select_publication_artifact(self, project_id, algorithm_id, version_id, **_):
        raise PlatformError("EXTERNAL_WEIGHT_AUTOMATIC_SELECTION","当前交付成果由可信转换完成时间自动确定",version_id,
                            "无需手工选择；历史成果不会因手工请求覆盖当前模型。",410)

    def _artifact_review(self, artifact, version, peers):
        peers = [row for row in peers if self._delivery_key(row) == self._delivery_key(artifact)]
        mapping=self._artifact_mapping_state(artifact).get("mapping") or {}
        plan=weight_recovery_plan(artifact,peers,str(mapping.get("compute_platform_id") or artifact.get("compute_platform_id") or ""))
        choices=version.get("_automatic_delivery_choices") or {}
        selected=choices.get(self._delivery_key(artifact)) or self._delivery_selection(version,artifact)
        ids={str(r["external_weight_id"]) for r in peers if r.get("active",1) and r.get("external_weight_id") and self._delivery_key(r)==self._delivery_key(artifact)}
        plan.update(requested_artifact_id=str(selected.get("artifact_id") or ""),review_required=bool(plan["review_required"] or selected.get("error") or len(ids)>1),
                    reason=selected.get("error") or ("同一芯片存在多个远端Weight ID" if len(ids)>1 else plan["reason"]),
                    suggested_operation=plan["suggested_operation"] if plan["review_required"] else "AUTOMATIC_EDIT" if ids else "AUTOMATIC_ADD",replacement_contract_status="OPENAPI_FIELDS_CONFIRMED")
        return plan

    def _artifact_projection(self, artifact_id: str) -> Dict[str, Any] | None:
        canonical = self.model_assets.repository.get(str(artifact_id))
        mapping = self.repository.artifact_publication(
            str(artifact_id), provider=PROVIDER_CHANGLIAN,
        )
        if canonical is None and mapping is None:
            return None
        return {**dict(canonical or {}), **dict(mapping or {})}

    def _publication_artifacts(self, publication_key: str, *, include_inactive=False) -> list[Dict[str, Any]]:
        result: list[Dict[str, Any]] = []
        for mapping in self.repository.artifact_publications(
            publication_key, provider=PROVIDER_CHANGLIAN, include_inactive=include_inactive,
        ):
            projection = self._artifact_projection(str(mapping.get("artifact_id") or ""))
            if projection is not None:
                result.append({**projection,**mapping})
        result.sort(key=lambda row: (str(row.get("target") or ""), str(row.get("file_name") or "")))
        return result

    def _assert_artifact_publications_reconciled(self, publication_key: str) -> None:
        conflicts = [
            row for row in self.repository.artifact_publications(
                publication_key, provider=PROVIDER_CHANGLIAN,
            )
            if str(row.get("sync_status") or "").upper() == "UNKNOWN"
            and "MIGRATION_CONFLICT" in str(row.get("last_error") or "")
        ]
        if conflicts:
            raise PlatformError(
                "EXTERNAL_ARTIFACT_PUBLICATION_RECONCILIATION_REQUIRED",
                "外部权重映射存在迁移冲突",
                "；".join(str(row.get("last_error") or "") for row in conflicts)[:2000],
                "请人工核对旧 Weight ID 与 provider artifact publication 映射；冲突解决前平台不会新增或修改远端权重。",
                409,
            )

    def public_config(self) -> Dict[str, Any]:
        config = self.repository.config()
        sources = []
        credential_store = self.storage_credentials_factory()
        for source in self.storage_sources_factory().list():
            state = credential_store.public_state(source.secret_ref) if source.secret_ref else {"configured": False, "masked": ""}
            sources.append(source.to_public_dict(
                secret_configured=bool(state.get("configured")),
                secret_masked=str(state.get("masked") or ""),
            ))
        external_cache = self.external_repository.cache()
        return _provider_browser_response({
            "config": config,
            "storage_sources": sources,
            "compute_platforms": external_cache.get("compute_platforms") or [],
            "chip_dictionary": self._local_chip_dictionary(),
            "local_catalog": self._mapping_catalog(),
            "mapping_diagnostics": self._mapping_diagnostics(config),
        })

    def _mapping_catalog(self):
        from .compute_platform_catalog import conversion_templates
        catalog = self.model_assets.repository.conversion_catalog()
        adapters = {row["id"]: row.get("adapter", "") for row in conversion_templates()}
        return {**catalog, "vendors": [{**row, "adapter": adapters.get(row.get("template_id"), "")} for row in catalog["vendors"]]}

    def _validate_stable_binding(self, key, mapping, catalog):
        vendor_id = str(mapping.get("local_vendor_id") or "")
        vendor = next((row for row in catalog["vendors"] if row["id"] == vendor_id), None)
        if not vendor or key != "vendor:" + vendor_id:
            raise PlatformError("EXTERNAL_LOCAL_VENDOR_INVALID", "本地厂商稳定ID不存在或绑定键不一致", key, "请从本地字典重新选择。", 409)
        chips = {row["id"]: row for row in catalog["chips"]}
        parent = str(mapping.get("compute_platform_id") or "")
        remote = self._compute_catalog()
        if parent:
            self._assert_current_compute_platform(parent)
            if compute_platform_parent(remote[parent]):
                raise PlatformError("EXTERNAL_VENDOR_PARENT_REQUIRED", "厂商必须绑定有效的顶级厂商分类", parent, "请选择厂商父分类。", 409)
        if mapping.get("chip_mappings") and not parent:
            raise PlatformError("EXTERNAL_COMPUTE_PARENT_REQUIRED", "芯片绑定缺少厂商父分类", key, "请先选择远端厂商。", 409)
        if parent and not vendor.get("enabled", True):
            raise PlatformError("EXTERNAL_LOCAL_VENDOR_DISABLED", "本地厂商已停用", vendor_id, "保留历史绑定，不能创建新的有效绑定。", 409)
        for chip_id, remote_id in (mapping.get("chip_mappings") or {}).items():
            chip = chips.get(chip_id)
            if not chip or chip["vendor_id"] != vendor_id or not chip.get("enabled", True):
                raise PlatformError("EXTERNAL_LOCAL_CHIP_INVALID", "芯片稳定ID不存在、已停用或不属于该厂商", chip_id, "请选择本地字典的有效芯片。", 409)
            if not compute_platform_active(remote, remote_id) or not compute_platform_is_descendant(remote, remote_id, parent) or compute_platform_has_children(remote, remote_id):
                raise PlatformError("EXTERNAL_COMPUTE_CHILD_MAPPING_INVALID", "远端芯片不是该厂商下有效的具体芯片分类", str(remote_id), "请核对真实parentId分类关系。", 409)

    def _validate_mapping_config(self, body, previous, expected_catalog_revision):
        catalog = self._mapping_catalog()
        if expected_catalog_revision is not None and expected_catalog_revision != catalog["revision"]:
            raise PlatformError("EXTERNAL_LOCAL_CATALOG_REVISION_CONFLICT", "本地厂商芯片字典已变化", str(catalog["revision"]), "请刷新并核对草稿。", 409)
        old = previous.get("target_mappings") or {}
        parents, children = {}, {}
        for key, mapping in body["target_mappings"].items():
            if key.startswith("vendor:"):
                if mapping != old.get(key) and mapping.get("enabled", True):
                    candidate = dict(mapping)
                    previous_mapping = old.get(key) or {}
                    if mapping.get("compute_platform_id") == previous_mapping.get("compute_platform_id") and mapping.get("local_vendor_id") == previous_mapping.get("local_vendor_id"):
                        candidate["chip_mappings"] = {chip: remote for chip, remote in (mapping.get("chip_mappings") or {}).items() if remote != (previous_mapping.get("chip_mappings") or {}).get(chip)}
                    self._validate_stable_binding(key, candidate, catalog)
                if not mapping.get("enabled", True):
                    continue
                parent = str(mapping.get("compute_platform_id") or "")
                if parent and parent in parents:
                    raise PlatformError("EXTERNAL_VENDOR_MAPPING_CONFLICT", "一个远端厂商只能绑定一个本地厂商", parent, "请解除冲突后保存。", 409)
                if parent: parents[parent] = key
                for chip_id, remote_id in (mapping.get("chip_mappings") or {}).items():
                    if remote_id in children:
                        raise PlatformError("EXTERNAL_CHIP_MAPPING_CONFLICT", "一个远端芯片只能绑定一个本地芯片", str(remote_id), "请解除冲突后保存。", 409)
                    children[remote_id] = chip_id
            elif mapping != old.get(key) and mapping.get("enabled", True):
                parent = str(mapping.get("compute_platform_id") or "")
                if parent: self._assert_current_compute_platform(parent, target=key)
                if mapping.get("chip_mappings"):
                    if not parent: raise PlatformError("EXTERNAL_COMPUTE_PARENT_REQUIRED", "芯片绑定缺少父级算力环境", key, "请先绑定父级环境。", 422)
                    self._validated_chip_bindings(key, parent, mapping["chip_mappings"])

    def _mapping_diagnostics(self, config):
        catalog = self._mapping_catalog()
        mappings = config.get("target_mappings") or {}
        states, proposals = {}, []
        for vendor in catalog["vendors"]:
            key = "vendor:" + vendor["id"]
            mapping = mappings.get(key) or {}
            status, reason = "UNBOUND", "尚未绑定远端厂商"
            if mapping.get("compute_platform_id"):
                try:
                    self._validate_stable_binding(key, mapping, catalog)
                    status, reason = ("BOUND", "已绑定") if mapping.get("enabled", True) else ("DISABLED", "已停用发布")
                except PlatformError as error:
                    status, reason = "INVALID", error.message + "：" + error.detail
            states[vendor["id"]] = {"status": status, "reason": reason}
            legacy = mappings.get(vendor["adapter"]) or {}
            if key in mappings or not legacy.get("compute_platform_id"):
                continue
            siblings = [row for row in catalog["vendors"] if row["adapter"] == vendor["adapter"]]
            candidate = {**legacy, "local_vendor_id": vendor["id"], "chip_mappings": {}}
            chips = [row for row in catalog["chips"] if row["vendor_id"] == vendor["id"]]
            reason = "同一SDK Adapter存在多个本地厂商，旧映射归属待确认" if len(siblings) != 1 else ""
            for code, remote_id in (legacy.get("chip_mappings") or {}).items():
                matches = [row for row in chips if local_chip_key(row.get("sdk_code")) == local_chip_key(code)]
                if len(matches) != 1:
                    reason = "旧SDK编码无法唯一对应本地芯片稳定ID"; break
                candidate["chip_mappings"][matches[0]["id"]] = remote_id
            if not reason:
                try: self._validate_stable_binding(key, candidate, catalog)
                except PlatformError as error: reason = error.message
            proposals.append({"legacy_target": vendor["adapter"], "local_vendor_id": vendor["id"], "status": "REVIEW" if reason else "READY", "reason": reason or "Adapter与SDK目标关系唯一，点击采用后仍需保存", "mapping": candidate})
        return {"vendors": states, "legacy_proposals": proposals}

    def _local_chip_dictionary(self):
        from .compute_platform_catalog import conversion_templates
        catalog=self.model_assets.repository.conversion_catalog()
        templates={t["id"]:t.get("adapter") for t in conversion_templates()}
        vendors={v["id"]:templates.get(v.get("template_id")) for v in catalog["vendors"] if v.get("enabled",True)}
        result={}
        for chip in catalog["chips"]:
            adapter=vendors.get(chip["vendor_id"])
            if adapter and chip.get("enabled",True):
                result.setdefault(adapter,[]).append(chip["sdk_code"].upper())
        return result

    def _compute_catalog(self) -> dict[str, dict[str, Any]]:
        rows = self.external_repository.cache().get("compute_platforms") or []
        try:
            return compute_platform_catalog(rows)
        except ValueError as error:
            raise PlatformError(
                "EXTERNAL_COMPUTE_PLATFORM_HIERARCHY_INVALID",
                "畅联云算力环境层级数据无效",
                str(error), "请重新同步完整的算力环境主数据并检查 parentId。", 409,
            ) from error

    def _assert_current_compute_platform(self, compute_platform_id: Any, *, target: str = "") -> str:
        value = str(compute_platform_id or "").strip()
        if not value:
            return ""
        current = self._compute_catalog()
        if not current:
            raise PlatformError(
                "EXTERNAL_COMPUTE_PLATFORM_CACHE_REQUIRED",
                "尚未同步畅联云算力环境",
                f"转换目标 {target or '-'} 配置了算力环境 {value}，但本平台没有可校验的最新算力环境主数据。",
                "请先在“配置中心 → 平台对接”执行“立即同步”，再重新选择算力环境。",
                409,
            )
        if not compute_platform_active(current, value):
            raise PlatformError(
                "EXTERNAL_COMPUTE_PLATFORM_MAPPING_STALE",
                "畅联云算力环境映射已失效",
                f"转换目标 {target or '-'} 对应的 computePlatformId={value} 已不存在、被删除或其父级失效。",
                "请先同步畅联云主数据，重新确认父子分类绑定；平台不会自动改挂。",
                409,
            )
        return value

    def _validated_chip_bindings(
        self, target: str, parent_id: str, bindings: Mapping[str, str],
    ) -> dict[str, str]:
        catalog = self._compute_catalog()
        normalized: dict[str, str] = {}
        for local_code, remote_id in bindings.items():
            chip = local_chip_key(local_code)
            if not chip or not re.fullmatch(r"[A-Z0-9]{2,64}", chip) or chip in normalized:
                raise PlatformError(
                    "EXTERNAL_COMPUTE_CHIP_MAPPING_INVALID",
                    "本地芯片字典编号重复或不合法", f"{target}: {local_code}",
                    "同一转换目标的芯片编号归一化后必须唯一。", 422,
                )
            leaf = str(remote_id or "").strip()
            if leaf in normalized.values():
                raise PlatformError("EXTERNAL_CHIP_MAPPING_CONFLICT", "远端芯片已被另一条本地芯片绑定", leaf, "请解除重复绑定。", 409)
            if not compute_platform_active(catalog, leaf) or not compute_platform_is_descendant(catalog, leaf, parent_id):
                raise PlatformError(
                    "EXTERNAL_COMPUTE_CHILD_MAPPING_INVALID",
                    "芯片绑定不属于指定的有效父级算力环境",
                    f"{target}/{chip}: {parent_id} -> {leaf}",
                    "请从该父级算力环境下的有效子分类中明确选择，不能根据名称猜测。", 409,
                )
            normalized[chip] = leaf
        return normalized

    def save_config(self, payload: ExternalPublishConfigPayload) -> Dict[str, Any]:
        source_id = str(payload.storage_source_id or "").strip()
        if source_id and self.storage_sources_factory().get(source_id) is None:
            raise PlatformError(
                "ARTIFACT_STORAGE_SOURCE_NOT_FOUND", "模型发布存储源不存在", source_id,
                "请在存储源配置中创建或恢复该存储源。", 404,
            )
        if payload.public_base_url and not str(payload.public_base_url).startswith(("http://", "https://")):
            raise PlatformError(
                "ARTIFACT_PUBLIC_URL_INVALID", "模型下载服务地址格式不正确", str(payload.public_base_url),
                "请填写以 http:// 或 https:// 开头的本平台外部访问地址。", 422,
            )
        saved = self.repository.save_config(payload, validator=self._validate_mapping_config)
        # Legacy compatibility only. Runtime reads the StorageSource and the
        # artifact binding; this moves old values to those owners once.
        self._migrate_legacy_storage_binding(source_id, str(payload.public_base_url or ""))
        return saved

    def _external_client(self) -> PublishingChangLianClient:
        config = self.external_repository.config()
        if str(config.get("mode") or "local") != "external" or str(config.get("provider") or "") != "changlian":
            raise PlatformError(
                "EXTERNAL_PLATFORM_NOT_ACTIVE", "当前未启用新畅联主数据", "外部平台配置未处于新畅联模式。",
                "请先在“配置中心 → 平台对接”启用并同步新畅联。", 409,
            )
        ref = str(config.get("credential_ref") or EXTERNAL_PLATFORM_DEFAULT_CONFIG["credential_ref"])
        credentials = SecretCredentialStore(self.external_secret_store_factory()).get(ref) or {}
        client = self.client_factory(
            base_url=str(config.get("base_url") or ""),
            access_key=str(credentials.get("access_key_id") or ""),
            access_secret=str(credentials.get("access_secret") or ""),
            endpoints=ChangLianEndpoints.from_mapping(config.get("endpoints")),
            audit_callback=self.audit.record,
        )
        if isinstance(client, ChangLianClient):
            client._external_enabled_check = self._assert_external_enabled
        return client

    def _assert_external_enabled(self) -> None:
        if str(self.external_repository.config().get("mode") or "local") != "external":
            raise PlatformError(
                "EXTERNAL_PLATFORM_NOT_ACTIVE", "已切换独立部署模式", "外部平台总开关处于关闭状态。",
                "如需恢复远端发布，请先在“平台对接”开启总开关。", 409,
            )

    def _provider(self, project_id: str, source_id: str):
        source = self.storage_sources_factory().get(source_id)
        if source is None:
            raise PlatformError(
                "ARTIFACT_STORAGE_SOURCE_NOT_FOUND", "模型发布存储源不存在", source_id,
                "请重新选择模型发布存储源。", 404,
            )
        secret: Mapping[str, str] = {}
        if source.secret_ref:
            secret = self.storage_credentials_factory().get(source.secret_ref) or {}
        return StorageProviderFactory(
            data_dir=self.data_dir,
            project_dir=self.project_dir(project_id),
            credentials={source.id: secret},
        ).create(source)

    def _algorithm_version(self, project_id: str, algorithm_id: str, version_id: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
        algorithms = list_algorithms(self.algorithms_file(project_id))
        algorithm = next((row for row in algorithms if str(row.get("id") or "") == str(algorithm_id)), None)
        if algorithm is None:
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", algorithm_id, "请刷新算法列表。", 404)
        if str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL or str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN:
            raise PlatformError(
                "ALGORITHM_NOT_EXTERNAL", "当前算法不是新畅联算法", str(algorithm.get("name") or algorithm_id),
                "只有来源为新畅联的算法版本可以同步到新畅联。", 409,
            )
        version = next((row for row in algorithm.get("versions") or [] if str(row.get("id") or "") == str(version_id)), None)
        if version is None:
            raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", version_id, "请刷新算法列表。", 404)
        return dict(algorithm), dict(version)

    def _assert_current_external_identity(
        self,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
    ) -> None:
        deletion_state = str(algorithm.get("external_deletion_status") or "NORMAL")
        if deletion_state != "NORMAL":
            raise PlatformError(
                "EXTERNAL_PRODUCT_DELETION_UNVERIFIED", "该算法远端身份待核实，暂缓新发布",
                deletion_state, "请在同步详情重新核实；已有训练和转换任务继续保留。", 409,
            )
        if algorithm.get("external_active") is False:
            raise PlatformError(
                "EXTERNAL_ALGORITHM_INACTIVE",
                "该畅联云算法已下架，不能发布新版本",
                str(algorithm.get("name") or algorithm.get("id") or ""),
                "请先在新畅联恢复该算法产品并执行“立即同步”；历史训练成果仍会保留。",
                409,
            )
        assert_external_algorithm_master_data_current(self.data_dir, algorithm)
        version_analysis_id = str(version.get("external_analysis_id") or "").strip()
        if not version_analysis_id:
            raise PlatformError(
                "EXTERNAL_VERSION_ANALYSIS_MISSING",
                "该训练版本缺少畅联云分析方式绑定，不能发布",
                str(version.get("version_name") or version.get("id") or ""),
                "历史版本不能使用算法当前默认分析方式补写。请仅发布训练时已明确保存 analysisId 的版本。",
                409,
            )
        trainable_analysis_ids = self._trainable_analysis_ids(algorithm)
        if version_analysis_id not in trainable_analysis_ids:
            raise PlatformError(
                "EXTERNAL_VERSION_ANALYSIS_STALE",
                "该训练版本绑定的畅联云分析方式当前不可训练",
                version_analysis_id,
                "请先执行“立即同步”并核对该分析方式仍满足 status=1 且 analysisType=1；平台不会改绑到其他分析方式。",
                409,
            )

    def _external_identity_state(
        self,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
    ) -> Dict[str, Any]:
        try:
            self._assert_current_external_identity(algorithm, version)
            return {"ready": True, "issues": []}
        except PlatformError as error:
            return {
                "ready": False,
                "issues": [{
                    "code": str(getattr(error, "code", "") or "EXTERNAL_IDENTITY_NOT_READY"),
                    "message": str(getattr(error, "message", "") or error),
                    "detail": str(getattr(error, "detail", "") or ""),
                    "solution": str(getattr(error, "solution", "") or ""),
                }],
            }

    def _conversion_jobs(self, project_id: str, algorithm_id: str, version_id: str) -> list[Dict[str, Any]]:
        project = self.project_dir(project_id)
        # The Agent commit root is authoritative when the same durable task ID
        # also exists in the legacy/control-plane deployment root.
        roots = (project / "deploy" / "jobs", project / "deployment" / "jobs")
        rows: list[Dict[str, Any]] = []
        seen: set[str] = set()
        for root in roots:
            for job_file in root.glob("*/job.json") if root.exists() else ():
                job = _json_load(job_file, {})
                if not isinstance(job, dict):
                    continue
                source = job.get("source_meta") or {}
                trace = job.get("source_trace") or {}
                exact = (
                    (str(source.get("algorithm_id") or "") == str(algorithm_id) and str(source.get("version_id") or "") == str(version_id))
                    or (str(trace.get("algorithm_id") or "") == str(algorithm_id) and str(trace.get("version_id") or "") == str(version_id))
                    or str(job.get("source_id") or "") == f"version::{algorithm_id}::{version_id}"
                )
                identity = str(job.get("id") or job_file.resolve())
                if exact and identity not in seen:
                    seen.add(identity)
                    rows.append(job)
        return rows

    def conversion_active(self, project_id: str, algorithm_id: str, version_id: str) -> bool:
        return any(str(job.get("status") or "").strip().lower() in ACTIVE_CONVERSION_STATUSES for job in self._conversion_jobs(project_id, algorithm_id, version_id))





    _yolo_architecture = staticmethod(yolo_architecture)
    _frozen_weight_labels = staticmethod(frozen_weight_labels)
    _weight_model_metadata = staticmethod(weight_model_metadata)

    def _snapshot_weight_labels(self, version):
        return snapshot_weight_labels(self.data_dir, version)

    def discover_artifacts(self, project_id: str, algorithm: Mapping[str, Any], version: Mapping[str, Any]) -> list[Dict[str, Any]]:
        config=self.repository.config()
        rows=self.model_assets.discover_version_artifacts(project_id,algorithm,version)
        original_path=next((str(version.get(k) or "").strip() for k in ("stored_path","best_path","last_path","path") if str(version.get(k) or "").strip()),"")
        result=[]
        for source in rows:
            if source["target"]=="original" and (not config.get("publish_original_model") or str(Path(original_path).resolve())!=source["source_path"]):
                continue
            full=dict(source.get("metadata") or {})
            weight={k:v for k,v in full.items() if k in {"image_width","image_height","yolo_version","tags"}}
            row={**source,"chip_code":_canonical_chip_code(source.get("chip_code")),"weight_metadata":weight,"model_metadata":full}
            provided=self._weight_metadata_payload(row)
            missing=[k for k in ("imageWidth","imageHeight","yoloVersion","fileSize","fileSha256","tags") if k not in provided]
            row.update(metadata_complete=not missing,metadata_note="部分扩展信息未提供："+", ".join(missing) if missing else "")
            result.append(row)
        return result

    def _mapping(self, target: str) -> Dict[str, Any] | None:
        mappings = self.repository.config().get("target_mappings") or {}
        row = mappings.get(str(target)) or {}
        if not isinstance(row, dict) or row.get("enabled") is False or not str(row.get("compute_platform_id") or "").strip():
            return None
        mapping = dict(row)
        mapping["compute_platform_id"] = self._assert_current_compute_platform(
            mapping.get("compute_platform_id"),
            target=str(target),
        )
        return mapping

    def _mapping_state(self, target: str) -> Dict[str, Any]:
        mappings = self.repository.config().get("target_mappings") or {}
        row = mappings.get(str(target)) or {}
        if not isinstance(row, dict):
            row = {}
        if row.get("enabled") is False:
            return {
                "status": "ignored",
                "enabled": False,
                "mapping": None,
                "detail": "该转换目标已明确关闭畅联云权重发布",
            }
        compute_platform_id = str(row.get("compute_platform_id") or "").strip()
        if not compute_platform_id:
            return {
                "status": "blocked",
                "enabled": True,
                "mapping": None,
                "detail": "尚未配置畅联云算力环境",
            }
        try:
            mapping = self._mapping(target)
        except PlatformError as error:
            return {
                "status": "blocked",
                "enabled": True,
                "mapping": None,
                "detail": str(getattr(error, "detail", "") or getattr(error, "message", "") or error),
                "code": str(getattr(error, "code", "") or ""),
                "message": str(getattr(error, "message", "") or error),
                "solution": str(getattr(error, "solution", "") or ""),
                "status_code": int(getattr(error, "status_code", 409) or 409),
            }
        return {
            "status": "mapped",
            "enabled": True,
            "mapping": mapping,
            "detail": str((mapping or {}).get("compute_platform_id") or ""),
        }

    def _stable_artifact_mapping(self, artifact):
        target = str(artifact.get("target") or "").lower()
        if target in {"original", "onnx", "paddle_inference"}:
            return None
        catalog = self._mapping_catalog()
        vendors = {row["id"]: row for row in catalog["vendors"]}
        chips = {row["id"]: row for row in catalog["chips"]}
        metadata = artifact.get("metadata") or {}
        scopes = [artifact, metadata] + [metadata[key] for key in ("conversion_parameters", "conversion_params") if isinstance(metadata.get(key), dict)]
        identities = {key: {str(row[key]) for row in scopes if row.get(key)} for key in ("local_vendor_id", "local_chip_id")}
        if any(len(values) > 1 for values in identities.values()):
            return self._blocked_chip_state("EXTERNAL_LOCAL_IDENTITY_CONFLICT", "产物与转换任务本地身份冲突", "请核对原任务及ModelArtifact，不会猜测绑定。")
        vendor_id = next(iter(identities["local_vendor_id"]), "")
        chip_id = next(iter(identities["local_chip_id"]), "")
        actual = local_chip_key(artifact.get("chip_code"))
        if not chip_id:
            matches = [row for row in catalog["chips"] if (not vendor_id or row["vendor_id"] == vendor_id) and vendors[row["vendor_id"]].get("adapter") == target and local_chip_key(row.get("sdk_code")) == actual and actual]
            if len(matches) > 1:
                return self._blocked_chip_state("EXTERNAL_LOCAL_IDENTITY_AMBIGUOUS", "历史SDK目标对应多个本地芯片身份", "请先核对任务归属，禁止选取第一个候选。")
            if len(matches) == 1: chip_id = matches[0]["id"]
        chip = chips.get(chip_id)
        if not chip and not vendor_id and not chip_id and not any(row.get("adapter") == target for row in vendors.values()):
            return None  # Unambiguous pre-dictionary legacy contract remains readable.
        if not chip or (vendor_id and chip["vendor_id"] != vendor_id):
            return self._blocked_chip_state("EXTERNAL_LOCAL_IDENTITY_INVALID", "产物缺少可核验的本地芯片归属", "请核对稳定厂商/芯片ID与原转换合同。")
        vendor_id = chip["vendor_id"]
        vendor = vendors.get(vendor_id) or {}
        if vendor.get("adapter") != target or not actual or local_chip_key(chip.get("sdk_code")) != actual:
            return self._blocked_chip_state("EXTERNAL_LOCAL_SDK_IDENTITY_CONFLICT", "产物SDK目标与本地稳定身份不一致", "禁止通过名称或其他Adapter的映射发布。")
        if not chip.get("enabled", True) or not vendor.get("enabled", True):
            return self._blocked_chip_state("EXTERNAL_LOCAL_IDENTITY_DISABLED", "本地厂商或芯片已停用", "历史记录保留，相关外部发布暂停。")
        mappings = self.repository.config().get("target_mappings") or {}
        key = "vendor:" + vendor_id
        if key not in mappings:
            siblings = [row for row in vendors.values() if row.get("adapter") == target]
            canonical = any(name.startswith("vendor:") and vendors.get(row.get("local_vendor_id"), {}).get("adapter") == target for name, row in mappings.items())
            legacy = mappings.get(target) or {}
            if len(siblings) == 1 and not canonical and (legacy.get("chip_mappings") or {}).get(actual):
                return None  # SDK contract + unique vendor + explicit legacy child binding.
            return self._blocked_chip_state("EXTERNAL_VENDOR_MAPPING_REQUIRED", "该本地厂商尚未完成稳定ID绑定", "请在厂商对应表确认绑定；不会借用同Adapter其他厂商。")
        mapping = mappings[key]
        if not mapping.get("enabled", True):
            return {"status": "ignored", "enabled": False, "mapping": None, "detail": "该本地厂商已停用外部发布"}
        remote_id = (mapping.get("chip_mappings") or {}).get(chip_id)
        if not remote_id:
            return self._blocked_chip_state("EXTERNAL_COMPUTE_CHIP_MAPPING_REQUIRED", "该本地芯片尚未绑定具体远端芯片", "请选择该厂商下实际芯片子分类，不能使用父级代替。")
        try:
            self._validate_stable_binding(key, {**mapping, "chip_mappings": {chip_id: remote_id}}, catalog)
            peers = [row for name, row in mappings.items() if name.startswith("vendor:") and row.get("enabled", True)]
            if sum(row.get("compute_platform_id") == mapping.get("compute_platform_id") for row in peers) != 1 or sum(list((row.get("chip_mappings") or {}).values()).count(remote_id) for row in peers) != 1:
                raise PlatformError("EXTERNAL_STABLE_MAPPING_CONFLICT", "当前绑定不满足双向唯一性", chip_id, "请核对绑定后重试。", 409)
        except PlatformError as error:
            return self._blocked_chip_state(error.code, error.message, error.solution)
        return {"status": "mapped", "enabled": True, "mapping": {**mapping, "compute_platform_id": remote_id}, "detail": remote_id}

    def _artifact_mapping_state(self, artifact: Mapping[str, Any]) -> Dict[str, Any]:
        stable = self._stable_artifact_mapping(artifact)
        if stable is not None:
            return stable
        target = str(artifact.get("target") or "").strip().lower()
        state = self._mapping_state(target)
        mapping = state.get("mapping")
        if not mapping:
            return state
        actual_chip = local_chip_key(artifact.get("chip_code"))
        if target == "sophon" and actual_chip not in {"BM1684X", "BM1688"}:
            return self._blocked_chip_state("MODEL_ARTIFACT_CHIP_REQUIRED",
                "BMODEL缺少经过确认的BM1684X/BM1688芯片身份", "请核对真实转换任务芯片，不能借用厂商映射猜测。")
        if target == "rockchip" and not actual_chip:
            return self._blocked_chip_state(
                "MODEL_ARTIFACT_CHIP_REQUIRED", "RKNN 产物缺少芯片身份：缺少真实转换硬件身份",
                "请检查转换任务的 chip/soc_version，不能从畅联云分类名称反推芯片。",
            )
        bindings = mapping.get("chip_mappings") or {}
        if not isinstance(bindings, Mapping):
            return self._blocked_chip_state(
                "EXTERNAL_COMPUTE_CHIP_MAPPING_INVALID", "芯片字典格式错误", "请重新保存厂商对应表。",
            )
        parent = str(mapping.get("compute_platform_id") or "")
        if actual_chip and bindings:
            bound = {local_chip_key(code): str(pid) for code, pid in bindings.items()}.get(actual_chip)
            if not bound:
                return self._blocked_chip_state(
                    "EXTERNAL_COMPUTE_CHIP_MAPPING_REQUIRED",
                    f"{target} / {actual_chip} 尚未绑定畅联云子分类",
                    "请在平台对接的厂商对应表中绑定该真实芯片型号。",
                )
            try:
                valid = self._validated_chip_bindings(target, parent, {actual_chip: bound})
            except PlatformError as error:
                return self._blocked_chip_state(error.code, error.message, error.solution)
            return {**state, "mapping": {**mapping, "compute_platform_id": valid[actual_chip]},
                    "detail": valid[actual_chip]}
        if target in {"rockchip", "sophon"}:
            catalog = self._compute_catalog()
            is_parent = compute_platform_has_children(catalog, parent)
            is_leaf = compute_platform_parent(catalog.get(parent, {})) != ""
            if is_parent or is_leaf:
                return self._blocked_chip_state(
                    "EXTERNAL_COMPUTE_CHIP_MAPPING_REQUIRED",
                    f"瑞芯微 {actual_chip} 尚未显式绑定具体子分类",
                    "请先选择一级父分类，再绑定本地芯片和实际子分类；不能直接把已有子分类当作任意芯片。",
                )
        # Historical flat mappings stay compatible. New hierarchical Rockchip
        # environments must use an explicit chip mapping and never guess a child.
        return state

    @staticmethod
    def _blocked_chip_state(code: str, message: str, solution: str) -> Dict[str, Any]:
        return {
            "status": "blocked", "enabled": True, "mapping": None,
            "detail": message, "code": code, "message": message,
            "solution": solution, "status_code": 409,
        }

    @staticmethod
    def _remote_version_id(row: Mapping[str, Any]) -> str:
        for key in ("algoVersionId", "algorithmVersionId", "versionId", "id"):
            if row.get(key) not in (None, ""):
                return str(row[key])
        return ""

    @staticmethod
    def _remote_version_analysis_id(row: Mapping[str, Any]) -> str:
        for key in ("analysisId", "algoProductAnalysisId", "productAnalysisId", "analysis_id"):
            if row.get(key) not in (None, ""):
                return str(row[key])
        return ""

    def _remote_version_match(
        self,
        rows: Iterable[Mapping[str, Any]],
        version_name: str,
        version_no: str,
        *,
        analysis_id: str = "",
        product_id: str = "",
    ) -> str:
        exact_ids: set[str] = set()
        incomplete_ids: set[str] = set()
        incomplete_without_id = 0
        expected_name = str(version_name or "").strip()
        expected_no = str(version_no or "").strip()
        expected_analysis = str(analysis_id or "").strip()
        expected_product = str(product_id or "").strip()
        require_number = bool(expected_no)
        for source in rows:
            row = dict(source)
            remote_name = str(row.get("versionName") or "").strip()
            remote_no = str(row.get("versionNo") or "").strip()
            name_matches = bool(remote_name) and remote_name == expected_name
            number_matches = (remote_no == expected_no) if require_number else True
            remote_analysis = self._remote_version_analysis_id(row)
            analysis_matches = not expected_analysis or remote_analysis == expected_analysis
            remote_product = str(row.get("productId") or row.get("product_id") or "").strip()
            product_matches = not expected_product or not remote_product or remote_product == expected_product
            remote_id = self._remote_version_id(row)

            if name_matches and number_matches and analysis_matches and product_matches:
                if remote_id:
                    exact_ids.add(remote_id)
                else:
                    incomplete_without_id += 1
                continue

            missing_name = not remote_name
            missing_number = require_number and not remote_no
            missing_analysis = bool(expected_analysis) and not remote_analysis
            number_compatible = (not require_number) or number_matches or missing_number
            no_explicit_conflict = (
                (name_matches or missing_name)
                and number_compatible
                and (analysis_matches or missing_analysis)
                and product_matches
            )
            has_identity_overlap = name_matches or (
                require_number and bool(remote_no) and remote_no == expected_no
            )
            if has_identity_overlap and no_explicit_conflict and (
                missing_name or missing_number or missing_analysis
            ):
                if remote_id:
                    incomplete_ids.add(remote_id)
                else:
                    incomplete_without_id += 1

        unresolved_incomplete_ids = incomplete_ids - exact_ids
        if len(exact_ids) == 1 and not unresolved_incomplete_ids and not incomplete_without_id:
            return next(iter(exact_ids))
        if len(exact_ids) > 1 or unresolved_incomplete_ids or incomplete_without_id:
            identity = (
                "versionName + versionNo + analysisId"
                if require_number else
                "versionName + analysisId"
            )
            raise PlatformError(
                "EXTERNAL_VERSION_RECOVERY_AMBIGUOUS",
                "无法唯一恢复新畅联算法版本",
                f"versionName={expected_name}; versionNo={expected_no or '-'}; analysisId={expected_analysis or '-'}; exact={len(exact_ids)}; incomplete={len(unresolved_incomplete_ids) + incomplete_without_id}",
                f"远端候选必须能由 {identity} 唯一确认；字段不足或多条候选时平台不会猜测或重复创建。",
                409,
            )
        return ""

    @staticmethod
    def _trainable_analysis_ids(algorithm: Mapping[str, Any]) -> set[str]:
        values: set[str] = set()
        for row in (algorithm.get("external_analyses") or []):
            if not isinstance(row, Mapping):
                continue
            analysis_id = str(row.get("analysis_id") or row.get("analysisId") or "").strip()
            analysis_type = str(row.get("analysis_type") or row.get("analysisType") or "").strip()
            status_value = row.get("status")
            status = "" if status_value is None else str(status_value).strip()
            if analysis_id and analysis_type == "1" and status == "1":
                values.add(analysis_id)
        return values

    @staticmethod
    def _algorithm_analysis_ids(algorithm: Mapping[str, Any]) -> set[str]:
        values = {
            str(value).strip()
            for value in (algorithm.get("external_analysis_ids") or [])
            if str(value or "").strip()
        }
        for row in (algorithm.get("external_analyses") or []):
            if not isinstance(row, Mapping):
                continue
            value = str(row.get("analysis_id") or row.get("analysisId") or "").strip()
            if value:
                values.add(value)
        default_id = str(algorithm.get("external_analysis_id") or "").strip()
        if default_id:
            values.add(default_id)
        return values

    def _recover_external_version(
        self,
        client: PublishingChangLianClient,
        product_id: str,
        version_name: str,
        version_no: str,
        *,
        analysis_id: str = "",
        require_complete: bool = False,
    ) -> str:
        query_errors: list[str] = []
        combined: list[Dict[str, Any]] = []
        read_rows = _recovery_rows if require_complete else extract_items
        try:
            combined.extend(read_rows(client.list_product_versions(product_id)))
        except Exception as error:
            query_errors.append(f"listByProduct: {error}")
        if analysis_id:
            try:
                combined.extend(read_rows(client.list_analysis_versions(analysis_id)))
            except Exception as error:
                query_errors.append(f"listByAnalysis: {error}")

        recovered = self._remote_version_match(
            combined,
            version_name,
            version_no,
            analysis_id=analysis_id,
            product_id=product_id,
        )
        if recovered and (not require_complete or not query_errors):
            return recovered
        if query_errors:
            raise PlatformError(
                "EXTERNAL_VERSION_RECOVERY_UNAVAILABLE",
                "无法查询新畅联算法版本进行幂等恢复",
                "；".join(query_errors),
                "恢复查询不可用时平台不会继续新增版本；请恢复新畅联查询接口后重试。",
                502,
            )
        return ""

    def _reconcile_version_create(self, publication, algorithm, version):
        """Settle a previously authorized create using only positive remote readback."""
        from .version_retirement_store import issue_delivery_evidence

        project_id, algorithm_id, version_id = (
            str(publication[key]) for key in ("project_id", "algorithm_id", "version_id")
        )
        key = str(publication["publication_key"])
        store, scope = self.repository._retirement_store(project_id)
        for prior in store.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True):
            steps = prior.get("steps") or prior.get("steps_json") or []
            if prior["kind"] != "publication_delivery" or f"version:{version_id}" not in steps:
                continue
            effects = (prior.get("evidence") or prior.get("evidence_json") or {}).get("delivery_effects", {})
            candidates = [
                (effect_id, effect) for effect_id, effect in effects.items()
                if effect["kind"] == "external_version_create" and effect["natural_key"] == key
                and (effect["state"] == "AUTHORIZED" or effect.get("observation", {}).get("source") == "remote_readback")
            ]
            if len(candidates) != 1:
                continue
            effect_id, effect = candidates[0]
            if any(other_id != effect_id and other["state"] != "OBSERVED" for other_id, other in effects.items()):
                continue

            analysis = str(version.get("external_analysis_id") or "").strip()
            name = str(version.get("version_name") or version_id).strip()
            number = str(version.get("version_no") or "").strip()
            payload = {"versionName": name, "analysisId": analysis}
            if number:
                payload["versionNo"] = number
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if not analysis or digest != effect["request_digest"]:
                raise PlatformError("EXTERNAL_VERSION_RECOVERY_IDENTITY_CHANGED", "原发布请求身份已变化", key,
                                    "请核对原请求及远端版本。", 409)

            reservation_id = str(prior["reservation_id"])
            try:
                if prior["state"] == "ACTIVE":
                    store.expire_reservation(**scope, reservation_id=reservation_id)
                recovery = store.reconcile_reservation(
                    **scope, reservation_id=reservation_id, owner=f"publisher-recovery:{uuid.uuid4().hex}",
                )
            except PlatformError as error:
                if error.code == "RESERVATION_NOT_EXPIRED":
                    raise PlatformError("EXTERNAL_VERSION_CREATE_UNKNOWN", "原发布请求仍在等待核对", key,
                                        "请等待现有执行或核对租约结束。", 409) from error
                raise

            recovered_id = self._recover_external_version(
                self._external_client(), str(algorithm.get("external_product_id") or ""),
                name, number, analysis_id=analysis, require_complete=True,
            )
            if not recovered_id:
                raise PlatformError("EXTERNAL_VERSION_CREATE_UNKNOWN", "无法确认原新增版本请求", key,
                                    "保留原请求，仅查询实际远端版本。", 409)

            observation = {"external_algo_version_id": recovered_id, "publication_key": key, "source": "remote_readback"}
            store.observe_recovered_delivery_effect(
                **scope, reservation={**recovery, "version_id": version_id}, effect_id=effect_id,
                kind="external_version_create", natural_key=key, request_digest=digest, observation=observation,
                apply_local=lambda: self.repository._bind_recovered_version(key, recovered_id),
            )
            proof = {
                **observation, "verdict": "done", "natural_key": key,
                "project_id": project_id, "algorithm_id": algorithm_id, "version_id": version_id,
            }
            store.release_reservation(
                **scope, reservation_id=reservation_id, owner=recovery["owner"], token=recovery["token"],
                evidence=issue_delivery_evidence(recovery, {"publication": proof}),
            )

    def _ensure_external_version(self, publication: Mapping[str, Any], algorithm: Mapping[str, Any], version: Mapping[str, Any], client: PublishingChangLianClient) -> str:
        existing = str(publication.get("external_algo_version_id") or "")
        if existing:
            return existing
        product_id = str(algorithm.get("external_product_id") or "")
        version_name = str(version.get("version_name") or version.get("id") or "").strip()
        version_no = str(version.get("version_no") or "").strip()
        if not version_name:
            raise PlatformError(
                "EXTERNAL_VERSION_IDENTITY_INCOMPLETE",
                "本地算法版本身份不完整",
                "versionName=-",
                "创建新畅联版本至少需要稳定的 versionName；versionNo 可为空。",
                409,
            )
        analysis_id = str(version.get("external_analysis_id") or "").strip()
        if not analysis_id:
            raise PlatformError(
                "EXTERNAL_VERSION_ANALYSIS_MISSING",
                "该训练版本缺少畅联云分析方式绑定，不能创建远端版本",
                version_name,
                "平台不会使用算法当前默认 analysisId 或 productId 猜测历史训练归属。",
                409,
            )
        try:
            recovered = self._recover_external_version(
                client, product_id, version_name, version_no, analysis_id=analysis_id,
            )
        except PlatformError as error:
            self.repository.patch_publication(
                str(publication["publication_key"]), status="UNKNOWN", last_error=str(error)
            )
            raise
        if recovered:
            self._write_confirmed_external_version(publication, recovered)
            return recovered

        payload: Dict[str, Any] = {
            "versionName": version_name,
            "analysisId": analysis_id,
        }
        if version_no:
            payload["versionNo"] = version_no
        observe = self._authorize_publication_effect(
            publication, "external_version_create", str(publication["publication_key"]), payload,
        )
        try:
            response = client.create_algorithm_version(payload)
        except Exception as error:
            try:
                recovered = self._recover_external_version(
                    client, product_id, version_name, version_no, analysis_id=analysis_id,
                )
            except PlatformError:
                recovered = ""
            if recovered:
                self._write_confirmed_external_version(publication, recovered)
                observe({"external_algo_version_id": recovered, "publication_key": publication["publication_key"]})
                return recovered
            self.repository.patch_publication(
                str(publication["publication_key"]), status="UNKNOWN", last_error=str(error)
            )
            raise PlatformError(
                "EXTERNAL_VERSION_CREATE_UNKNOWN",
                "新畅联算法版本创建结果无法确认",
                str(error),
                "请先检查新畅联版本列表；确认是否已生成该版本后，再执行重新同步。系统不会在结果未知时盲目重复创建。",
                502,
            ) from error
        version_id = _remote_id(response, ("algoVersionId", "algorithmVersionId", "versionId", "id"))
        if not version_id:
            try:
                version_id = self._recover_external_version(
                    client, product_id, version_name, version_no, analysis_id=analysis_id,
                )
            except PlatformError as error:
                self.repository.patch_publication(
                    str(publication["publication_key"]), status="UNKNOWN", last_error=str(error)
                )
                raise
        if not version_id:
            self.repository.patch_publication(
                str(publication["publication_key"]),
                status="UNKNOWN",
                last_error="新增版本接口未返回 algoVersionId，且版本列表无法反查",
            )
            raise PlatformError(
                "EXTERNAL_VERSION_ID_MISSING",
                "新畅联未返回算法版本 ID",
                "创建接口成功但没有可解析的 algoVersionId。",
                "请让新畅联创建版本接口直接返回 algoVersionId，或确认版本列表接口路径可用于反查。",
                502,
            )
        self._write_confirmed_external_version(publication, version_id)
        observe({"external_algo_version_id": version_id, "publication_key": publication["publication_key"]})
        return version_id

    def _write_confirmed_external_version(self, publication, version_id):
        key = str(publication["publication_key"])
        proof = {"external_algo_version_id": version_id, "publication_key": key}
        observe = self._authorize_publication_effect(publication, "external_version_writeback", key, proof)
        self.repository.patch_publication(
            key, external_algo_version_id=version_id, status="VERSION_READY", last_error="",
        )
        observe(proof)

    def _authorize_publication_effect(self, row, kind, natural_key, payload):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        return authorize_model_delivery_effect(
            self.data_dir, str(row["project_id"]), str(row["algorithm_id"]), str(row["version_id"]),
            kind, natural_key, request_digest=digest,
        )

    def _reuse_uploaded_model_asset(self, artifact: Mapping[str, Any]) -> Dict[str, Any] | None:
        """Reuse an already verified object for the same version/content.

        Remote TRAINING can upload the primary model directly to canonical model
        storage before the ChangLian publication worker runs. Reusing that object
        avoids storing the same model twice under "best" and "original" keys.
        """
        config = self.model_assets.repository.config()
        source_id = str(config.get("storage_source_id") or "").strip()
        digest = str(artifact.get("source_sha256") or artifact.get("sha256") or "").strip().lower()
        if not source_id or not digest:
            return None
        expected_target = _artifact_target_identity(artifact.get("target"))
        expected_chip = str(artifact.get("chip_code") or "").strip().lower()
        rows = self.model_assets.repository.list(
            project_id=str(artifact.get("project_id") or ""),
            algorithm_id=str(artifact.get("algorithm_id") or ""),
            version_id=str(artifact.get("version_id") or ""),
            limit=500,
        )
        for row in rows:
            if (
                str(row.get("sha256") or "").strip().lower() != digest
                or _artifact_target_identity(row.get("target")) != expected_target
                or str(row.get("chip_code") or "").strip().lower() != expected_chip
                or str(row.get("storage_source_id") or "") != source_id
                or str(row.get("storage_status") or "").upper() != "UPLOADED"
                or not str(row.get("object_key") or "").strip()
            ):
                continue
            try:
                provider = self.model_assets._provider(str(row.get("project_id") or ""), source_id)
                meta = provider.stat(str(row["object_key"]))
                if int(meta.size_bytes) != int(artifact.get("size_bytes") or 0):
                    continue
                if meta.sha256 and str(meta.sha256).strip().lower() != digest:
                    continue
            except Exception:
                continue
            return row
        return None

    @staticmethod
    def _assert_upload_source_identity(artifact: Mapping[str, Any]) -> None:
        """Reject replaced model bytes after discovery, including same-size changes."""
        path = Path(str(artifact.get("source_path") or "")).expanduser()
        expected_sha = str(artifact.get("source_sha256") or artifact.get("sha256") or "").lower()
        expected_size = int(artifact.get("size_bytes") or 0)
        if (
            not re.fullmatch(r"[0-9a-f]{64}", expected_sha)
            or expected_size <= 0
            or not path.is_file()
            or path.stat().st_size != expected_size
            or _sha256(path) != expected_sha
        ):
            raise PlatformError(
                "MODEL_ARTIFACT_SOURCE_IDENTITY_CHANGED",
                "模型源文件内容与发现时的产物身份不一致",
                str(artifact.get("file_name") or ""),
                "请重新发现并发布当前产物，不允许沿用旧文件的大小和 SHA256。",
                409,
            )

    def _upload_artifact(self, artifact: Mapping[str, Any], algorithm: Mapping[str, Any], version: Mapping[str, Any]) -> Dict[str, Any]:
        self._assert_upload_source_identity(artifact)
        discovered = {
            "artifact_id": str(artifact["artifact_id"]),
            "project_id": str(artifact["project_id"]),
            "algorithm_id": str(artifact["algorithm_id"]),
            "version_id": str(artifact["version_id"]),
            "artifact_kind": "original" if str(artifact.get("target") or "") == "original" else "conversion",
            "target": str(artifact.get("target") or "unknown"),
            "conversion_job_id": str(artifact.get("conversion_job_id") or ""),
            "file_name": str(artifact["file_name"]),
            "source_path": str(artifact["source_path"]),
            "sha256": str(artifact.get("source_sha256") or artifact.get("sha256") or ""),
            "size_bytes": int(artifact["size_bytes"]),
            "metadata": {"chip_code": str(artifact.get("chip_code") or ""),
                         **dict(artifact.get("model_metadata") or {}),
                         **dict(artifact.get("weight_metadata") or {})},
        }
        stored = self._reuse_uploaded_model_asset(artifact) or self.model_assets.ensure_uploaded(discovered)
        if str(stored.get("storage_status") or "").upper() != "UPLOADED":
            raise RuntimeError(str(stored.get("storage_error") or "算法产物上传失败"))
        public_url = self.model_assets.public_url(stored)
        if not public_url:
            raise PlatformError(
                "MODEL_ARTIFACT_PUBLIC_URL_REQUIRED",
                "算法产物缺少长期访问地址",
                str(stored.get("object_key") or ""),
                "请到“存储配置 → 算法与转换结果存储”填写 OSS Bucket 域名或 CDN 域名。",
                409,
            )
        if public_url != str(stored.get("public_url") or ""):
            provider_mapping = self.repository.artifact_publication(
                str(stored["artifact_id"]), provider=PROVIDER_CHANGLIAN,
            )
            if provider_mapping and str(provider_mapping.get("external_weight_id") or ""):
                self.repository.patch_artifact_publication(
                    str(stored["artifact_id"]),
                    provider=PROVIDER_CHANGLIAN,
                    sync_status="PENDING",
                    last_error="",
                )
            stored = self.model_assets.repository.patch(
                str(stored["artifact_id"]), public_url=public_url,
            )
        self._assert_upload_source_identity(artifact)
        # Include fresh verified input metadata even when the OSS file is
        # reused; the canonical object bytes and identity remain unchanged.
        metadata = {key: value for key, value in dict(stored.get('metadata') or {}).items()
                    if key not in {'image_width', 'image_height', 'yolo_version', 'tags'}}
        metadata.update(discovered['metadata'])
        return {**self.model_assets.repository.upsert({**stored, 'metadata': metadata}),
                'weight_metadata': dict(artifact.get('weight_metadata') or {})}

    @staticmethod
    def _weight_metadata_payload(artifact: Mapping[str, Any]) -> Dict[str, Any]:
        """Encode only verified optional facts; absence never gates delivery."""
        payload: Dict[str, Any] = {}
        size = artifact.get('size_bytes')
        if type(size) is int and 0 < size < 2**63:
            payload['fileSize'] = size
        digest = str(artifact.get("sha256") or "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", digest):
            payload["fileSha256"] = digest
        metadata = artifact.get("metadata") or {}
        metadata = metadata if isinstance(metadata, Mapping) else {}
        for field, source in (("imageWidth", "image_width"), ("imageHeight", "image_height")):
            if source in metadata:
                value = metadata[source]
                if type(value) is int and 32 <= value <= 8192:
                    payload[field] = value
        yolo_version = str(metadata.get("yolo_version") or "").strip()
        if re.fullmatch(r"YOLOv\d+[nsmlx]", yolo_version):
            payload["yoloVersion"] = yolo_version
        prepared = artifact.get('weight_metadata')
        if (metadata.get('label_validation_status') not in {'CONFLICT', 'UNKNOWN'}
                and (not isinstance(prepared, Mapping) or not prepared or bool(prepared.get('tags')))
                and isinstance(metadata.get('tags'), list) and metadata['tags']
                and all(isinstance(tag, str) and tag.strip() == tag and tag for tag in metadata['tags'])
                and len(set(metadata['tags'])) == len(metadata['tags'])):
            payload["tags"] = list(metadata["tags"])
        return payload

    @classmethod
    def _weight_artifact_payload(cls, artifact: Mapping[str, Any]) -> Dict[str, Any]:
        target = str(artifact.get("target") or "").strip().lower()
        chip_code = _canonical_chip_code(artifact.get("remote_chip_code") or "")
        payload: Dict[str, Any] = {
            "computePlatformId": str(artifact.get("compute_platform_id") or "").strip(),
            "fileName": str(artifact.get("file_name") or "").strip(),
            "filePath": str(artifact.get("public_url") or "").strip(),
        }
        if chip_code:
            payload["chipCode"] = chip_code
        missing = [field for field in ("computePlatformId", "fileName", "filePath") if not payload.get(field)]
        if target == "sophon" and chip_code not in {"BM1684X", "BM1688"}:
            raise PlatformError("MODEL_ARTIFACT_CHIP_REQUIRED", "BMODEL真实芯片身份不正确", chip_code,
                "必须由实际转换任务提供BM1684X/BM1688，不能复用瑞芯微或未知芯片。", 409)
        if target == "rockchip" and not chip_code:
            missing.append("chipCode")
        if missing:
            raise PlatformError(
                "EXTERNAL_WEIGHT_CONTRACT_INCOMPLETE",
                "新畅联权重发布字段不完整",
                "缺少字段：" + ", ".join(missing),
                "algoVersionId、computePlatformId、fileName、filePath 按平台业务合同必须具备；chipCode 仅在 RKNN/rockchip 等芯片相关产物上强制要求，original 通用模型允许为空。",
                409,
            )
        return {**payload, **cls._weight_metadata_payload(artifact)}

    @classmethod
    def _weight_payload(cls, artifact: Mapping[str, Any], external_version_id: str) -> Dict[str, Any]:
        payload = {
            "algoVersionId": str(external_version_id or "").strip(),
            **cls._weight_artifact_payload(artifact),
        }
        if not payload["algoVersionId"]:
            raise PlatformError(
                "EXTERNAL_WEIGHT_CONTRACT_INCOMPLETE",
                "新畅联权重发布字段不完整",
                "缺少字段：algoVersionId",
                "创建 Weight 时必须具备 algoVersionId；chipCode 对通用 original 模型不是必填。",
                409,
            )
        return payload

    def _weight_slot_rows(self, rows, artifact):
        """Separate generic output formats even when chipCode is blank.

        A PT training Weight and an ONNX Weight can legally share an empty
        chipCode. Exclude only POSITIVELY foreign model extensions. Unknown
        remote formats and explicitly recorded owner IDs remain candidates
        and still require identity review; do not silently create duplicates.
        """
        slot = self._delivery_key(artifact)
        candidates = list(rows)
        own_suffixes = _DELIVERABLE_SUFFIXES.get(str(artifact.get("target") or "").lower())
        if own_suffixes:
            known_suffixes = {".pt", ".pth", ".pdparams", ".safetensors", ".ckpt"}
            for suffix_set in _DELIVERABLE_SUFFIXES.values():
                known_suffixes.update(suffix_set)
            foreign_suffixes = known_suffixes - own_suffixes
            owner_id = str(artifact.get("external_weight_id") or "").strip()
            candidates = [
                row for row in candidates
                if Path(str(row.get("fileName") or row.get("name") or "")).suffix.lower() not in foreign_suffixes
                or (owner_id and self._remote_weight_id(row) == owner_id)
            ]
        if "|vendor:" not in slot:
            return candidates
        vendor_id = slot.split("|vendor:", 1)[1].split("|chip:", 1)[0]
        mappings = self.repository.config().get("target_mappings") or {}
        state = self._stable_artifact_mapping(artifact) or {}
        if state.get("status") != "mapped" or str((state.get("mapping") or {}).get("compute_platform_id") or "") != str(artifact.get("compute_platform_id") or ""):
            return list(rows)
        catalog = self._mapping_catalog()
        excluded = set()
        for key, binding in mappings.items():
            if not key.startswith("vendor:") or key == "vendor:" + vendor_id or not binding.get("enabled", True):
                continue
            try:
                self._validate_stable_binding(key, binding, catalog)
            except PlatformError:
                continue
            excluded.update(str(value) for value in (binding.get("chip_mappings") or {}).values())
        return [row for row in candidates if str(row.get("computePlatformId") or "") not in excluded or self._remote_weight_id(row) == str(artifact.get("external_weight_id") or "")]

    def _recover_weight_from_rows(
        self,
        rows: Iterable[Mapping[str, Any]],
        artifact: Mapping[str, Any],
    ) -> str:
        exact_ids: set[str] = set()
        related: list[Mapping[str, Any]] = []
        expected_chip = _canonical_chip_code(artifact.get("remote_chip_code") or "")
        for row in self._weight_slot_rows(rows, artifact):
            same_file = str(row.get("fileName") or row.get("name") or "") == str(artifact.get("file_name") or "")
            same_platform = str(row.get("computePlatformId") or "") == str(artifact.get("compute_platform_id") or "")
            remote_chip = _canonical_chip_code(row.get("chipCode") or "")
            same_chip = remote_chip == expected_chip
            remote_path = str(row.get("filePath") or "").strip()
            expected_path = str(artifact.get("public_url") or "").strip()
            original = artifact.get("target") in {None,"original","training","best","last"}
            same_path = remote_path == expected_path or (not remote_path and (original or bool(row.get("fileSha256") and str(row["fileSha256"]).lower()==str(artifact.get("sha256") or "").lower())))
            if (row.get("algoVersionId") and artifact.get("external_algo_version_id") and str(row["algoVersionId"])!=str(artifact["external_algo_version_id"])) or (row.get("fileSha256") and str(row["fileSha256"]).lower()!=str(artifact.get("sha256") or "").lower()):
                if same_chip and (same_platform or not original): related.append(row)
                continue
            if same_file and same_platform and same_chip and same_path:
                weight_id = self._remote_weight_id(row)
                if weight_id:
                    exact_ids.add(weight_id)
                else:
                    related.append(row)
            elif same_chip and not original:
                related.append(row)
            elif same_file and same_platform and same_chip:
                related.append(row)
            elif same_file and same_platform and expected_chip and not remote_chip:
                related.append(row)
        if len(exact_ids) > 1 or related:
            raise PlatformError(
                "EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS",
                "无法唯一恢复新畅联权重文件",
                f"fileName={artifact.get('file_name') or '-'}; computePlatformId={artifact.get('compute_platform_id') or '-'}; chipCode={artifact.get('remote_chip_code') or '-'}; exact={len(exact_ids)}; related={len(related)}",
                "恢复必须由 fileName + computePlatformId + 可用的 chipCode 唯一确认；无 chipCode 的 original 使用空芯片身份，远端返回 filePath 时还必须与当前长期地址一致。",
                409,
            )
        if len(exact_ids) == 1:
            return next(iter(exact_ids))
        return ""

    def _recover_weight(self, client: PublishingChangLianClient, external_version_id: str, artifact: Mapping[str, Any]) -> str:
        try:
            rows = extract_items(client.list_version_weights(external_version_id))
        except Exception as error:
            raise PlatformError(
                "EXTERNAL_WEIGHT_RECOVERY_UNAVAILABLE",
                "无法查询新畅联权重进行幂等恢复",
                str(error),
                "恢复查询不可用时平台不会继续新增权重；请恢复 listByVersion 后重试。",
                502,
            ) from error
        return self._recover_weight_from_rows(rows, {**artifact,"external_algo_version_id":external_version_id})

    @staticmethod
    def _remote_weight_id(row: Mapping[str, Any]) -> str:
        for key in ("weightId", "algorithmWeightId", "id"):
            if row.get(key) not in (None, ""):
                return str(row[key])
        return ""

    @classmethod
    def _remote_weight_contract_matches(
        cls,
        row: Mapping[str, Any],
        artifact: Mapping[str, Any],
        *,
        weight_id: str = "",
        confirmed_payload: Mapping[str, Any] | None = None,
    ) -> bool:
        if weight_id and cls._remote_weight_id(row) != str(weight_id):
            return False
        base_matches = (
            str(row.get("fileName") or row.get("name") or "") == str(artifact.get("file_name") or "")
            and str(row.get("computePlatformId") or "") == str(artifact.get("compute_platform_id") or "")
            and _canonical_chip_code(row.get("chipCode") or "") == _canonical_chip_code(artifact.get("remote_chip_code") or "")
            and str(row.get("filePath") or "") == str(artifact.get("public_url") or "")
        )
        if not base_matches:
            return False
        expected = cls._weight_metadata_payload(artifact)
        return all(
            row.get(key) == value if key in row else (confirmed_payload or {}).get(key) == value
            for key, value in expected.items()
        )

    def _weight_readback_observation(self, current, external_version_id, client, payload, weight_id, *, rows=None, remote=None, strict_metadata=False):
        intent=json.loads(str(current.get("remote_metadata_json") or "{}"))
        strict_metadata=strict_metadata or bool(intent.get("metadata_only") and intent.get("write_error"))
        if rows is None: rows=extract_items(client.list_version_weights(external_version_id))
        matches=[r for r in rows if self._remote_weight_id(r)==str(weight_id)]
        if len(matches)!=1:
            raise PlatformError("EXTERNAL_WEIGHT_READBACK_UNCONFIRMED","新增或更新后的Weight未唯一读回",str(weight_id),"保持UNKNOWN，仅查询恢复，不重复新增。",409)
        if remote is None:
            remote=_remote_data(client.weight_info(weight_id)) if callable(getattr(client,"weight_info",None)) else matches[0]
        if not isinstance(remote,Mapping) or str(remote.get("algoVersionId") or "")!=str(external_version_id):
            raise PlatformError("EXTERNAL_WEIGHT_READBACK_UNCONFIRMED","读回Weight版本归属未确认",str(weight_id),"不会仅凭HTTP成功确认。",409)
        if not self._remote_weight_contract_matches(remote,current,weight_id=str(weight_id),confirmed_payload=None if strict_metadata else payload):
            raise PlatformError("EXTERNAL_WEIGHT_READBACK_MISMATCH","远端Weight尚未持久化目标文件或参数",str(weight_id),"保留实际错误和UNKNOWN状态，禁止delete/add绕过。",409)
        same_chip={self._remote_weight_id(r) for r in self._weight_slot_rows(rows,current) if _canonical_chip_code(r.get("chipCode"))==_canonical_chip_code(current.get("remote_chip_code"))}
        if current.get("target")!="original" and same_chip!={str(weight_id)}:
            raise PlatformError("EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS","同版本芯片远端Weight不唯一",str(weight_id),"停止自动写入，请管理员核对身份冲突。",409)
        observation=json.loads(str(current.get("remote_metadata_json") or "{}"))
        observation.update(weight_id=str(weight_id),write_pending=False,readback_confirmed=True,checked_at=utc_now(),source="getInfo" if callable(getattr(client,"weight_info",None)) else "listByVersion",tags_present="tags" in remote,tags=remote.get("tags"),remote=dict(remote))
        return observation

    def _confirm_weight_readback(self, current, external_version_id, client, payload, weight_id, *, previous_artifact_ids=(), rows=None, remote=None, strict_metadata=False):
        observation = self._weight_readback_observation(
            current, external_version_id, client, payload, weight_id,
            rows=rows, remote=remote, strict_metadata=strict_metadata,
        )
        record_writeback = None
        identity = tuple(str(current.get(key) or "") for key in ("project_id", "algorithm_id", "version_id"))
        if model_delivery_is_reserved(self.data_dir, *identity):
            record_writeback = self._authorize_publication_effect(
                current, "weight_writeback", str(current["artifact_id"]), payload,
            )
        patched=self.repository.confirm_weight_publication(current["artifact_id"],weight_id,payload,observation,previous_artifact_ids=previous_artifact_ids)
        if record_writeback is not None:
            record_writeback({"artifact_id": current["artifact_id"], "external_weight_id": weight_id})
        return {**dict(current),**patched}

    def _reconcile_weight_write(self, publication, client):
        from .version_retirement_store import issue_delivery_evidence

        project_id, algorithm_id, version_id = (
            str(publication[field]) for field in ("project_id", "algorithm_id", "version_id")
        )
        key = str(publication["publication_key"])
        external_id = str(publication.get("external_algo_version_id") or "")
        if not external_id:
            return 0
        store, scope = self.repository._retirement_store(project_id)
        recovered_count = 0
        for prior in store.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True):
            steps = prior.get("steps") or prior.get("steps_json") or []
            if prior["kind"] != "publication_delivery" or f"version:{version_id}" not in steps:
                continue
            effects = (prior.get("evidence") or prior.get("evidence_json") or {}).get("delivery_effects", {})
            candidates = [(effect_id, effect) for effect_id, effect in effects.items()
                          if effect["kind"] in {"weight_create", "weight_edit"}
                          and (effect["state"] == "AUTHORIZED" or effect.get("observation", {}).get("source") == "remote_readback")]
            if not candidates:
                continue
            reservation_id = str(prior["reservation_id"])
            try:
                if prior["state"] == "ACTIVE":
                    store.expire_reservation(**scope, reservation_id=reservation_id)
                recovery = store.reconcile_reservation(
                    **scope, reservation_id=reservation_id, owner=f"publisher-recovery:{uuid.uuid4().hex}",
                )
            except PlatformError as error:
                if error.code != "RESERVATION_NOT_EXPIRED":
                    raise
                raise self._weight_recovery_error(candidates[0][1], error) from error

            try:
                first_error = None
                receipt = None
                for effect_id, effect in candidates:
                    try:
                        receipt = self._recover_weight_effect(
                            key, external_id, client, store, scope, {**recovery, "version_id": version_id},
                            effect_id, effect,
                        )
                    except (PlatformError, ValueError, RuntimeError, OSError) as error:
                        if first_error is None:
                            first_error = self._weight_recovery_error(effect, error)
                    else:
                        recovered_count += 1
                if first_error is not None:
                    raise first_error
                proof = {**receipt, "verdict": "done", "natural_key": key, "project_id": project_id,
                         "algorithm_id": algorithm_id, "version_id": version_id}
                store.release_reservation(
                    **scope, reservation_id=reservation_id, owner=recovery["owner"], token=recovery["token"],
                    evidence=issue_delivery_evidence(recovery, {"publication": proof}),
                )
            finally:
                store.handoff_weight_recovery(**scope, reservation=recovery)
        return recovered_count

    @staticmethod
    def _weight_recovery_error(effect, error):
        code = "EXTERNAL_WEIGHT_EDIT_UNKNOWN" if effect["kind"] == "weight_edit" else "EXTERNAL_WEIGHT_RECOVERY_INCOMPLETE"
        return PlatformError(code, "原 Weight 写入仍未确认", str(error), "保留原预约，仅核对原请求。", 409)

    def _recover_weight_effect(self, key, external_id, client, store, scope, recovery, effect_id, effect):
        is_edit = effect["kind"] == "weight_edit"
        matched = []
        for artifact in self._publication_artifacts(key):
            intent = json.loads(str(artifact.get("remote_metadata_json") or "{}"))
            payload = intent.get("desired")
            if not isinstance(payload, dict) or intent.get("operation") != ("EDIT" if is_edit else "ADD"):
                continue
            if str(payload.get("algoVersionId") or "") != external_id:
                continue
            weight_id = str(artifact.get("external_weight_id") or "")
            natural_key = weight_id if is_edit else f"{external_id}:{payload.get('computePlatformId', '')}:{payload.get('chipCode', '')}"
            request = {"weightId": weight_id, **payload} if is_edit else payload
            digest = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if (natural_key, digest) == (effect["natural_key"], effect["request_digest"]):
                matched.append((artifact, intent, payload, weight_id))
        if len(matched) != 1:
            raise PlatformError("EXTERNAL_WEIGHT_RECOVERY_IDENTITY_CHANGED", "无法唯一绑定原 Weight 请求", key,
                                "保留原请求，核对该权重的本地和远端身份。", 409)
        artifact, intent, payload, weight_id = matched[0]
        rows = _recovery_rows(client.list_version_weights(external_id))
        if not is_edit:
            discovered_id = self._recover_weight_from_rows(rows, {**artifact, "external_algo_version_id": external_id})
            if not discovered_id or (weight_id and weight_id != discovered_id):
                raise PlatformError("EXTERNAL_WEIGHT_READBACK_UNCONFIRMED", "无法唯一读回原权重", key, status_code=409)
            weight_id = discovered_id
        observation = self._weight_readback_observation(
            artifact, external_id, client, payload, weight_id, rows=rows,
            strict_metadata=True,
        )
        receipt = {"artifact_id": artifact["artifact_id"], "external_weight_id": weight_id, "source": "remote_readback"}
        store.observe_recovered_delivery_effect(
            **scope, reservation=recovery, effect_id=effect_id,
            kind=effect["kind"], natural_key=effect["natural_key"], request_digest=effect["request_digest"],
            observation=receipt,
            apply_local=lambda: self.repository._write_confirmed_weight(
                artifact["artifact_id"], weight_id, payload, observation, tuple(intent.get("artifact_ids") or ()),
            ),
        )
        return receipt

    @staticmethod
    def _unconfirmed_weight_write(artifact):
        if artifact.get("sync_status")!="UNKNOWN": return False
        observation=json.loads(str(artifact.get("remote_metadata_json") or "{}"))
        return bool(observation.get("write_pending") or str(artifact.get("last_error") or "").startswith(("EXTERNAL_WEIGHT_CREATE_UNKNOWN:","EXTERNAL_WEIGHT_EDIT_UNKNOWN:")))

    def _sync_conversion_weight(self, current, external_version_id, client, *, confirmed_artifact_id: str = ""):
        _,version=self._algorithm_version(current["project_id"],current["algorithm_id"],current["version_id"])
        if confirmed_artifact_id:
            if str(current.get("artifact_id") or "") != str(confirmed_artifact_id):
                raise PlatformError("EXTERNAL_WEIGHT_STALE_COMPLETION","确认权重身份与待发送产物不一致",str(current.get("artifact_id") or ""),
                                    "仅发送本次确认登记的那个 BModel，未发送远端写入。",409)
        else:
            selected=self._delivery_selection(version,current)
            if selected.get("error"):
                raise PlatformError(selected["code"], selected["error"], str(current["artifact_id"]), "请核对旧交付身份；未发送远端写入。", 409)
            if selected.get("artifact_id") and (selected["artifact_id"]!=current["artifact_id"] or selected.get("sha256")!=current.get("sha256")):
                raise PlatformError("EXTERNAL_WEIGHT_STALE_COMPLETION","历史成果不再对外写入",current["artifact_id"],"较新的当前成果保持不变。",409)
        payload=self._weight_payload(current,external_version_id)
        rows=extract_items(client.list_version_weights(external_version_id))
        slot_peers=[r for r in self._publication_artifacts(current["publication_key"]) if self._delivery_key(r)==self._delivery_key(current) and r["artifact_id"]!=current["artifact_id"]]
        for pending in slot_peers:
            if not self._unconfirmed_weight_write(pending): continue
            observation=json.loads(str(pending.get("remote_metadata_json") or "{}"))
            try:
                pending_id=str(pending.get("external_weight_id") or self._recover_weight_from_rows(rows,{**pending,"external_algo_version_id":external_version_id}))
                if not pending_id: raise ValueError("远端尚未返回先前请求的唯一Weight ID")
                self._confirm_weight_readback(pending,external_version_id,client,self._weight_payload(pending,external_version_id),pending_id,
                    previous_artifact_ids=tuple(observation.get("artifact_ids") or ()),rows=rows)
            except (PlatformError,ValueError) as error:
                raise PlatformError("EXTERNAL_WEIGHT_SLOT_WRITE_UNKNOWN","同芯片先前写入未确认，暂停较新成果写入",str(error),
                                    "原发布Owner只读恢复后自动继续，不允许跨Artifact重复add/edit。",409) from error
        if confirmed_artifact_id and any(str(r.get("external_weight_id") or "") for r in slot_peers):
            # Single-weight confirmation never edits/overwrites a weight owned
            # by another artifact in the same slot.
            raise PlatformError("EXTERNAL_WEIGHT_SLOT_OCCUPIED_BY_OTHER_ARTIFACT",
                                "同一芯片槽位已有其他产物权重", str(current["artifact_id"]),
                                "保留既有相邻权重，不覆盖、不新增；请人工核对后再决定。", 409)
        related=[r for r in self._weight_slot_rows(rows,current) if _canonical_chip_code(r.get("chipCode"))==_canonical_chip_code(current.get("remote_chip_code"))]
        ids={self._remote_weight_id(r) for r in related}
        if len(ids)>1 or "" in ids:
            raise PlatformError("EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS","当前芯片远端Weight身份不唯一",str(sorted(ids)),"不按同名替换，不新增，不删除。",409)
        if confirmed_artifact_id and ids:
            own_id = str(current.get("external_weight_id") or "")
            recovering_unknown = (str(current.get("sync_status") or "").upper() == "UNKNOWN"
                                  and "EXTERNAL_WEIGHT_CREATE_UNKNOWN" in str(current.get("last_error") or ""))
            if (not own_id or ids - {own_id}) and not recovering_unknown:
                raise PlatformError("EXTERNAL_WEIGHT_SLOT_OCCUPIED_BY_OTHER_ARTIFACT",
                                    "同一芯片槽位远端已有其他权重身份", str(sorted(ids)),
                                    "不覆盖既有相邻权重，不重复新增。", 409)
        peers=slot_peers
        owner_ids={str(r["external_weight_id"]) for r in peers if r.get("external_weight_id")}
        known_ids=owner_ids|({str(current["external_weight_id"])} if current.get("external_weight_id") else set())
        if len(known_ids)>1 or (ids and known_ids and not ids.issubset(known_ids)):
            raise PlatformError("EXTERNAL_WEIGHT_OWNER_CONFLICT","本地与远端当前Weight身份冲突",str(sorted(ids|owner_ids)),"保留历史，停止自动写入。",409)
        if not ids:
            if known_ids:
                if not callable(getattr(client,"weight_info",None)) or any(_remote_data(client.weight_info(i)) is not None for i in known_ids):
                    raise PlatformError("EXTERNAL_WEIGHT_ABSENCE_UNCONFIRMED","历史Weight是否不存在未确认",str(sorted(owner_ids)),"列表与详情须共同确认，不重复add。",409)
            return self._create_or_recover_weight(current,external_version_id,client,payload,previous_artifact_ids=tuple(r["artifact_id"] for r in peers if r.get("external_weight_id")))
        weight_id=next(iter(ids));remote=related[0]
        if callable(getattr(client,"weight_info",None)): remote=_remote_data(client.weight_info(weight_id))
        if not isinstance(remote,Mapping) or str(remote.get("algoVersionId") or "")!=str(external_version_id) or _canonical_chip_code(remote.get("chipCode"))!=_canonical_chip_code(current.get("remote_chip_code")) or not remote.get("filePath"):
            raise PlatformError("EXTERNAL_WEIGHT_EDIT_IDENTITY_UNCONFIRMED","远端Weight真实版本/芯片/文件身份未确认",weight_id,"不修改、不新增。",409)
        desired_platform=str(current.get("compute_platform_id") or "");old_platform=str(remote.get("computePlatformId") or "")
        if old_platform!=desired_platform:
            raise PlatformError("EXTERNAL_WEIGHT_PLATFORM_REMAP_REVIEW_REQUIRED","已有Weight算力分类发生变化",old_platform,"须独立核验迁移，禁止随字典变化静默改挂。",409)
        previous_ids=tuple(r["artifact_id"] for r in peers if str(r.get("external_weight_id") or "")==weight_id)
        bound={**current,"external_weight_id":weight_id}
        if self._remote_weight_contract_matches(remote,bound,weight_id=weight_id,confirmed_payload=json.loads(str(current.get("synced_payload_json") or "{}"))):
            return self._confirm_weight_readback(bound,external_version_id,client,payload,weight_id,previous_artifact_ids=previous_ids,rows=rows,remote=remote)
        intent=json.loads(str(current.get("remote_metadata_json") or "{}"))
        if intent.get("write_pending"):
            raise PlatformError("EXTERNAL_WEIGHT_EDIT_UNKNOWN","上次写入结果未确认，禁止再次覆盖",weight_id,"仅通过读回恢复；远端目标文件尚未确认。",409)
        before={"artifact_ids":list(previous_ids),"remote":dict(remote),"desired":dict(payload),"write_pending":True}
        self.repository.patch_artifact_publication(current["artifact_id"],external_weight_id=weight_id,sync_status="UNKNOWN",last_error="EXTERNAL_WEIGHT_EDIT_UNKNOWN: 自动更新待读回",remote_metadata_json=json.dumps(before,ensure_ascii=False))
        bound={**bound,"remote_metadata_json":json.dumps(before,ensure_ascii=False)}
        self.audit.record({"operation":"weight_replacement","stage":"before_edit","status":"UNKNOWN","project_id":current["project_id"],"algorithm_id":current["algorithm_id"],"version_id":current["version_id"],"artifact_id":current["artifact_id"],"request":before})
        return self._edit_existing_weight(bound,external_version_id,client,payload,remote_reference=remote,previous_artifact_ids=previous_ids)

    def _edit_existing_weight(
        self,
        current: Mapping[str, Any],
        external_version_id: str,
        client: PublishingChangLianClient,
        payload: Mapping[str, Any],
        *, remote_reference=None, previous_artifact_ids=(),
    ) -> Dict[str, Any]:
        external_weight_id = str(current.get("external_weight_id") or "").strip()
        if not external_weight_id:
            raise PlatformError(
                "EXTERNAL_WEIGHT_ID_MISSING",
                "新畅联权重文件 ID 缺失",
                str(current.get("file_name") or ""),
                "只能对已经唯一恢复到 weightId 的远端权重执行更新。",
                409,
            )
        # A remembered ID alone is not permission to edit an ambiguous remote
        # identity. Use the last confirmed core contract when names were changed.
        previous = json.loads(str(current.get("synced_payload_json") or "{}"))
        reference = {**current,
            "file_name": previous.get("fileName", current.get("file_name")),
            "compute_platform_id": previous.get("computePlatformId", current.get("compute_platform_id")),
            "remote_chip_code": previous.get("chipCode", current.get("remote_chip_code")),
            "public_url": previous.get("filePath", current.get("public_url"))}
        try:
            rows = extract_items(client.list_version_weights(external_version_id)) if remote_reference is None else []
            if remote_reference is None and self._recover_weight_from_rows(rows, reference) != external_weight_id:
                raise PlatformError("EXTERNAL_WEIGHT_EDIT_IDENTITY_UNCONFIRMED", "无法唯一确认原Weight身份", external_weight_id,
                    "请只读核对原Weight ID与文件映射；未发送edit或add。", 409)
        except Exception as error:
            changes = {"last_error":str(error)}
            if isinstance(error, PlatformError):
                changes["sync_status"] = "UNKNOWN"
            self.repository.patch_artifact_publication(str(current["artifact_id"]), **changes)
            raise
        edit_payload = {"weightId": external_weight_id, **dict(payload)}
        self.repository.patch_artifact_publication(str(current['artifact_id']), sync_status='UNKNOWN',
            last_error='EXTERNAL_WEIGHT_EDIT_UNKNOWN: 编辑请求待确认')
        metadata_only=all(str(reference.get(k) or "")==str(current.get(k) or "") for k in ("file_name","compute_platform_id","remote_chip_code","public_url")) if remote_reference is None else all(remote_reference.get(k)==payload.get(k) for k in ("fileName","computePlatformId","chipCode","filePath"))
        intent=json.loads(str(current.get("remote_metadata_json") or "{}"))
        intent.update(operation="EDIT",write_pending=True,metadata_only=metadata_only,desired=dict(payload))
        current={**current,"remote_metadata_json":json.dumps(intent,ensure_ascii=False)}
        self.repository.patch_artifact_publication(current["artifact_id"],remote_metadata_json=current["remote_metadata_json"])
        observe = self._authorize_publication_effect(current, "weight_edit", str(external_weight_id), edit_payload)
        write_error=None
        try:
            client.edit_weight(edit_payload)
        except Exception as error:
            write_error=error
            intent["write_error"]=str(error)
            current={**current,"remote_metadata_json":json.dumps(intent,ensure_ascii=False)}
            self.repository.patch_artifact_publication(current["artifact_id"],remote_metadata_json=current["remote_metadata_json"])
        try:
            confirmed = self._confirm_weight_readback(current,external_version_id,client,payload,external_weight_id,previous_artifact_ids=previous_artifact_ids,strict_metadata=bool(write_error and metadata_only))
            observe({"artifact_id": current["artifact_id"], "external_weight_id": external_weight_id})
            return confirmed
        except Exception as error:
            detail=str(write_error or error)
            self.repository.patch_artifact_publication(current["artifact_id"],sync_status="UNKNOWN",last_error=detail)
            raise PlatformError("EXTERNAL_WEIGHT_EDIT_UNKNOWN","新畅联Weight更新结果未读回确认",detail,
                                "保留原Weight ID和实际接口错误，仅查询恢复；不重复add或delete。",502) from error

    def _bind_recovered_weight(
        self,
        current: Mapping[str, Any],
        recovered_weight_id: str,
        external_version_id: str,
        client: PublishingChangLianClient,
        payload: Mapping[str, Any],
    ) -> Dict[str, Any]:
        owners = [r for r in self.repository.artifact_publications(str(current.get("publication_key") or ""))
                  if str(r.get("external_weight_id") or "")==str(recovered_weight_id) and r.get("artifact_id")!=current.get("artifact_id")]
        if owners:
            raise PlatformError("EXTERNAL_WEIGHT_OWNER_CONFLICT","远端Weight已有活动Artifact Owner",str(recovered_weight_id),"请核对历史别名，禁止将不同SHA成果重绑或重复认领。",409)
        patched = self.repository.patch_artifact_publication(
            str(current["artifact_id"]),
            provider=PROVIDER_CHANGLIAN,
            external_weight_id=str(recovered_weight_id),
            sync_status="PENDING",
            last_error="",
        )
        recovered = {**dict(current), **patched}
        return self._edit_existing_weight(
            recovered,
            external_version_id,
            client,
            payload,
        )

    def _sync_weight(self, artifact: Mapping[str, Any], external_version_id: str, client: PublishingChangLianClient) -> Dict[str, Any]:
        current = {**(self._artifact_projection(str(artifact["artifact_id"])) or {}), **dict(artifact)}
        if current.get("target")!="original":
            return self._sync_conversion_weight(current,external_version_id,client)
        payload = self._weight_payload(current, external_version_id)
        external_weight_id = str(current.get('external_weight_id') or '')
        confirmed = json.loads(str(current.get('synced_payload_json') or '{}'))
        if external_weight_id and str(current.get('sync_status') or '').upper() == 'SYNCED' and all(confirmed.get(key) == value for key, value in payload.items()):
            return current
        review_only=str(current.get("last_error") or "").startswith(("EXTERNAL_WEIGHT_REPLACEMENT_REVIEW_REQUIRED:","EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS:"))
        attempts = int(current.get("attempts") or 0) + 1
        mapping = self.repository.patch_artifact_publication(
            str(current["artifact_id"]),
            provider=PROVIDER_CHANGLIAN,
            attempts=attempts,
        )
        current = {**current, **mapping}
        if external_weight_id:
            if str(current.get('sync_status') or '').upper() == 'SYNCED':
                rows = extract_items(client.list_version_weights(external_version_id))
                if any(self._remote_weight_contract_matches(row, current, weight_id=external_weight_id) for row in rows):
                    patched = self.repository.patch_artifact_publication(str(current['artifact_id']),
                        synced_payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True))
                    return {**current, **patched}
            if str(current.get('sync_status') or '').upper() == 'UNKNOWN':
                rows = extract_items(client.list_version_weights(external_version_id))
                if any(self._remote_weight_contract_matches(row, current, weight_id=external_weight_id) for row in rows):
                    patched = self.repository.patch_artifact_publication(
                        str(current['artifact_id']), sync_status='SYNCED', last_error='',
                        synced_payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    )
                    return {**current, **patched}
                raise PlatformError('EXTERNAL_WEIGHT_EDIT_UNKNOWN', '权重元数据更新结果未确认',
                    external_weight_id, '远端未返回足够字段证明更新成功；请人工核对该weightId，平台不会盲目再次编辑或新增。', 409)
            return self._edit_existing_weight(
                current,
                external_version_id,
                client,
                payload,
            )
        return self._create_or_recover_weight(current,external_version_id,client,payload)

    def _create_or_recover_weight(self, current, external_version_id, client, payload, *, previous_artifact_ids=()):
        review_only=str(current.get("last_error") or "").startswith(("EXTERNAL_WEIGHT_REPLACEMENT_REVIEW_REQUIRED:","EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS:"))
        try:
            recovered = self._recover_weight(client, external_version_id, current)
        except PlatformError as error:
            self.repository.patch_artifact_publication(
                str(current["artifact_id"]), provider=PROVIDER_CHANGLIAN,
                sync_status=('PENDING' if error.code == 'EXTERNAL_WEIGHT_RECOVERY_UNAVAILABLE'
                             and str(current.get('sync_status') or '').upper() != 'UNKNOWN' else 'UNKNOWN'),
                last_error=str(error)
            )
            raise
        if recovered:
            return self._bind_recovered_weight(
                current,
                recovered,
                external_version_id,
                client,
                payload,
            )
        if str(current.get('sync_status') or '').upper() == 'UNKNOWN' and not review_only:
            raise PlatformError('EXTERNAL_WEIGHT_CREATE_UNKNOWN', '新畅联权重登记结果未确认',
                str(current.get('file_name') or ''), '尚未恢复唯一weightId，不能重复新增；请稍后查询或人工核对远端。', 409)
        intent={"operation":"ADD","write_pending":True,"desired":dict(payload),"artifact_ids":list(previous_artifact_ids),"prior_weight_id":str(current.get("external_weight_id") or "")}
        self.repository.patch_artifact_publication(str(current['artifact_id']), sync_status='UNKNOWN',
            external_weight_id='',last_error='EXTERNAL_WEIGHT_CREATE_UNKNOWN: 新增请求待确认',remote_metadata_json=json.dumps(intent,ensure_ascii=False))
        current={**current,"external_weight_id":"","remote_metadata_json":json.dumps(intent,ensure_ascii=False)}
        weight_key = f"{external_version_id}:{payload.get('computePlatformId', '')}:{payload.get('chipCode', '')}"
        observe = self._authorize_publication_effect(current, "weight_create", weight_key, payload)

        def confirm(weight_id):
            result = self._confirm_weight_readback(
                current, external_version_id, client, payload, weight_id,
                previous_artifact_ids=previous_artifact_ids,
            )
            observe({"artifact_id": current["artifact_id"], "external_weight_id": weight_id})
            return result

        try:
            response = client.create_weight(payload)
        except Exception as error:
            try:
                recovered = self._recover_weight(client, external_version_id, current)
            except PlatformError:
                recovered = ""
            if recovered:
                return confirm(recovered)
            self.repository.patch_artifact_publication(
                str(current["artifact_id"]), provider=PROVIDER_CHANGLIAN,
                sync_status="UNKNOWN", last_error=str(error),
            )
            raise PlatformError(
                "EXTERNAL_WEIGHT_CREATE_UNKNOWN", "新畅联权重文件登记结果无法确认", str(error),
                "请先检查新畅联该版本下的权重文件；系统不会在结果未知时盲目重复登记。", 502,
            ) from error
        weight_id = _remote_id(response, ("weightId", "algorithmWeightId", "id"))
        if not weight_id:
            try:
                recovered = self._recover_weight(client, external_version_id, current)
            except PlatformError as error:
                self.repository.patch_artifact_publication(
                    str(current["artifact_id"]), provider=PROVIDER_CHANGLIAN,
                    sync_status="UNKNOWN", last_error=str(error)
                )
                raise
            if recovered:
                return confirm(recovered)
        if not weight_id:
            self.repository.patch_artifact_publication(
                str(current["artifact_id"]), provider=PROVIDER_CHANGLIAN,
                sync_status="UNKNOWN", last_error="新增权重接口未返回 weightId，且列表无法反查",
            )
            raise PlatformError(
                "EXTERNAL_WEIGHT_ID_MISSING", "新畅联未返回权重文件 ID", str(current.get("file_name") or ""),
                "请让新畅联新增权重接口直接返回 weightId，或确认版本权重列表接口可用于反查。", 502,
            )
        self.repository.patch_artifact_publication(current["artifact_id"],external_weight_id=weight_id,sync_status="UNKNOWN",last_error="EXTERNAL_WEIGHT_CREATE_UNKNOWN: 等待远端读回")
        try:
            return confirm(weight_id)
        except Exception as error:
            self.repository.patch_artifact_publication(current["artifact_id"],sync_status="UNKNOWN",last_error=str(error))
            raise

    def _publish_transport_state(self) -> Dict[str, Any]:
        issues: list[Dict[str, str]] = []
        model_asset_config = self.model_assets.repository.config()
        storage_source_id = str(model_asset_config.get("storage_source_id") or "").strip()
        source = None
        if not storage_source_id:
            issues.append({
                "code": "MODEL_ARTIFACT_STORAGE_NOT_CONFIGURED",
                "message": "尚未配置算法与转换结果存储源",
            })
        else:
            source = self.storage_sources_factory().get(storage_source_id)
        if storage_source_id and source is None:
            issues.append({
                "code": "ARTIFACT_STORAGE_SOURCE_NOT_FOUND",
                "message": f"算法与转换结果存储源不存在：{storage_source_id}",
            })
        public_base_url = str((source.config if source else {}).get("public_base_url") or "").strip().rstrip("/")
        if source is not None and not public_base_url:
            issues.append({
                "code": "EXTERNAL_PUBLISH_CONFIG_INCOMPLETE",
                "message": "所选算法产物 StorageSource 尚未配置长期访问地址",
            })
        return {
            "ready": not issues,
            "public_base_url": public_base_url,
            "storage_source_id": storage_source_id,
            "issues": issues,
        }

    def _assert_publish_transport_ready(self) -> Dict[str, Any]:
        state = self._publish_transport_state()
        if state["ready"]:
            return state
        issue = state["issues"][0]
        code = str(issue.get("code") or "EXTERNAL_PUBLISH_CONFIG_INCOMPLETE")
        if code == "MODEL_ARTIFACT_STORAGE_NOT_CONFIGURED":
            raise PlatformError(
                code,
                "算法与转换结果存储尚未配置",
                str(issue.get("message") or ""),
                "请先到“存储配置 → 算法与转换结果存储”选择可用存储源并测试通过，再同步到新畅联。",
                409,
            )
        if code == "ARTIFACT_STORAGE_SOURCE_NOT_FOUND":
            raise PlatformError(
                code,
                "算法与转换结果存储源不存在",
                str(issue.get("message") or ""),
                "请到“存储配置 → 算法与转换结果存储”重新选择可用存储源。",
                404,
            )
        raise PlatformError(
            "EXTERNAL_PUBLISH_CONFIG_INCOMPLETE",
            "模型发布配置不完整",
            str(issue.get("message") or ""),
            "请到“存储配置 → 算法与转换结果存储”填写 OSS Bucket 域名或 CDN 长期访问域名。",
            422,
        )

    def publication_status(self, project_id: str, algorithm_id: str, version_id: str) -> Dict[str, Any]:
        algorithm, version = self._algorithm_version(project_id, algorithm_id, version_id)
        publication = self._version_publication(
            project_id, algorithm, version, create=False,
        )
        discovered = self.discover_artifacts(project_id, algorithm, version)
        mapped: list[Dict[str, Any]] = []
        blocked: list[Dict[str, Any]] = []
        ignored: list[Dict[str, Any]] = []
        classified: list[Dict[str, Any]] = []
        for item in discovered:
            state = self._artifact_mapping_state(item)
            row = {
                **dict(item),
                "publish_mapping_status": state["status"],
                "publish_mapping_detail": state.get("detail") or "",
            }
            if state.get("mapping"):
                row["compute_platform_id"] = str(state["mapping"].get("compute_platform_id") or "")
                row["mapped_chip_code"] = _canonical_chip_code(
                    item.get("chip_code") or state["mapping"].get("chip_code") or ""
                )
                mapped.append(row)
            elif state["status"] == "blocked":
                blocked.append(row)
            else:
                ignored.append(row)
            classified.append(row)

        original_mapped = [
            row for row in mapped
            if _artifact_target_identity(row.get("target")) == "training"
        ]
        original_blocked = [
            row for row in blocked
            if _artifact_target_identity(row.get("target")) == "training"
        ]
        deferred_conversions = [
            row for row in blocked
            if _artifact_target_identity(row.get("target")) != "training"
        ]
        conversion_active = self.conversion_active(project_id, algorithm_id, version_id)
        stored = self._publication_artifacts(str(publication['publication_key']),include_inactive=True) if publication else []
        requests = self.audit.latest_weight_requests(project_id, algorithm_id, version_id)
        weights = []
        local_assets = self.model_assets.repository.list(project_id=project_id,algorithm_id=algorithm_id,version_id=version_id,limit=500)
        choices=self._automatic_delivery_choices(version,classified)
        version={**version,"_automatic_delivery_choices":choices}
        for item in classified:
            current = next((row for row in stored if _artifact_target_identity(row.get('target')) == _artifact_target_identity(item.get('target'))
                            and row.get('sha256') == item.get('sha256')
                            and _canonical_chip_code(row.get('chip_code')) == _canonical_chip_code(item.get('chip_code'))), {})
            local = next((asset for asset in local_assets if _artifact_target_identity(asset.get('target'))==_artifact_target_identity(item.get('target'))
                          and asset.get('sha256')==item.get('sha256') and _canonical_chip_code(asset.get('chip_code'))==_canonical_chip_code(item.get('chip_code'))), {})
            row = {**local, **current, **item, 'artifact_id': current.get('artifact_id') or local.get('artifact_id') or item['artifact_id'],
                   'metadata': local.get('metadata') or current.get('metadata') or {}, 'frozen_tags': item['weight_metadata'].get('tags')}
            row['compute_platform_id']=current.get('compute_platform_id') or row.get('compute_platform_id')
            plan=self._artifact_review({**row,**current},version,[*local_assets,*stored])
            quality = delivery_artifact_quality_preflight(
                self.data_dir,
                {**row, 'metadata': item.get('metadata') or row.get('metadata') or {}},
            )
            row.update(
                quality_preflight=quality,
                formal_activation_eligible=quality['formal_activation_eligible'],
                delivery_presentation=quality['delivery_presentation'],
                hardware_acceptance=quality['hardware_acceptance'],
            )
            # A remote Weight may exist under an old computePlatformId even
            # when no local Weight owner ID was recovered. The attempted
            # publish records an explicit migration refusal: surface that
            # refusal as a review, not an apparently automatic-ready asset.
            remap_error = str(current.get("last_error") or "")
            if (remap_error.startswith("EXTERNAL_WEIGHT_PLATFORM_REMAP_REVIEW_REQUIRED")
                    and str(current.get("sync_status") or "").upper() != "SYNCED"):
                plan = {**plan, "review_required": True,
                        "code": "EXTERNAL_WEIGHT_PLATFORM_REMAP_REVIEW_REQUIRED",
                        "reason": remap_error,
                        "suggested_operation": "REVIEW_PLATFORM_MIGRATION",
                        "automatic_write_allowed": False}
            included=not plan["requested_artifact_id"] or plan["requested_artifact_id"]==row["artifact_id"]
            # Preserve old errors in recovery_plan for audit, but a superseded
            # conversion does not require another action on the current Weight.
            row.update(review_required=bool(included and plan["review_required"]),recovery_plan=plan,
                       requested_artifact_id=plan["requested_artifact_id"],remote_identity_status="READ_BACK" if json.loads(str(current.get("remote_metadata_json") or "{}")).get("readback_confirmed") and current.get("active",1) else "HISTORICAL_RECEIPT" if current.get("active")==0 else "PENDING_READBACK",
                       included_in_delivery=included,
                       delivery_role="HISTORICAL" if not included else "CONFIRMED_OWNER" if current.get("external_weight_id") else "AUTOMATIC_CURRENT" if plan["requested_artifact_id"]==row["artifact_id"] else "UNSELECTED" if plan["review_required"] else "SINGLE_CANDIDATE")
            row['remote_registered'] = bool(current.get('external_weight_id'))
            if str(current.get('sync_status') or '').upper() == 'UNKNOWN':
                row['metadata_sync_status'] = 'UNKNOWN'
            elif current.get('external_weight_id'):
                confirmed = json.loads(str(current.get('synced_payload_json') or '{}'))
                expected = self._weight_metadata_payload({**row, 'metadata': item['weight_metadata']})
                row['metadata_sync_status'] = 'SYNCED' if all(confirmed.get(key) == value for key, value in expected.items()) else 'PENDING'
            else:
                row['metadata_sync_status'] = 'PENDING'
            confirmed = json.loads(str(current.get('synced_payload_json') or '{}'))
            observed = json.loads(str(current.get('remote_metadata_json') or '{}'))
            if observed.get('weight_id') != str(current.get('external_weight_id') or ''):
                observed = {}
            prepared = self._weight_metadata_payload({**row, 'metadata': item['weight_metadata']})
            if (row['metadata'].get('label_validation_status') == 'CONFLICT'):
                prepared.pop('tags', None)
                row['metadata_sync_status'] = 'CONFLICT'
                row['metadata_note'] = str(row['metadata'].get('label_error') or '历史模型标签冲突，禁止自动补齐')
            request = requests.get(str(row.get('artifact_id') or ''), {})
            request_body = (request.get('request') or {}).get('json') or {}
            row.update(request_tags=request_body.get('tags'), request_status=request.get('status'),
                       request_audit_id=request.get('log_id'), request_endpoint=request.get('endpoint'))
            row.update(local_tags=row['metadata'].get('tags'), prepared_tags=prepared.get('tags'),
                       confirmed_tags=confirmed.get('tags'), remote_tags=observed.get('tags'),
                       remote_tags_status='READ_BACK' if observed.get('tags_present') else 'NOT_RETURNED' if observed else 'NOT_VERIFIED',
                       remote_tags_checked_at=observed.get('checked_at'))
            if (observed.get('tags_present') and prepared.get('tags') is not None
                    and observed.get('tags') != prepared['tags'] and row['metadata_sync_status'] not in {'UNKNOWN','CONFLICT'}):
                row['metadata_sync_status'] = 'PENDING'
            weights.append(row)
        current_original_hashes = {
            str(row.get("sha256") or "") for row in classified
            if _artifact_target_identity(row.get("target")) == "training" and row.get("sha256")
        }
        for current in [*stored, *local_assets]:
            if any(row.get('artifact_id') == current.get('artifact_id') for row in weights):
                continue
            plan=self._artifact_review(current,version,stored)
            # Best/last can both exist in historical asset storage. Only the
            # currently discovered frozen original is in this delivery slot.
            # Keep older originals visible for audit but do not count them as
            # blocking today's original Weight when the current one is present.
            historical_original = (
                _artifact_target_identity(current.get("target")) == "training"
                and bool(current_original_hashes)
                and str(current.get("sha256") or "") not in current_original_hashes
            )
            included=(not plan["requested_artifact_id"] or plan["requested_artifact_id"]==current["artifact_id"]) and not historical_original
            historical=not included
            weights.append({**current, 'remote_registered': bool(current.get('external_weight_id')),
                'included_in_delivery':included,'delivery_role':'HISTORICAL' if historical else 'UNVERIFIED',
                'requested_artifact_id':plan['requested_artifact_id'],
                'metadata_complete': False, 'metadata_sync_status': 'UNKNOWN',
                'last_error': (
                    '历史原始权重不属于当前冻结的原始模型；记录保留，远端身份未在本次核验'
                    if historical_original else
                    '已登记产物当前无法核验：源文件缺失或内容身份已改变，请管理员核对'
                ),
                'review_required':included,'remote_identity_status':'PENDING_READBACK' if included else 'HISTORICAL_RECEIPT',
                'recovery_plan':plan})
        transport = self._publish_transport_state()
        identity = self._external_identity_state(algorithm, version)
        # Reuse the per-Weight preflight for the diagnostic `discovered` rows so
        # every read-only artifact projection carries the same quality fields.
        quality_peers = [
            row for row in weights if row.get("quality_preflight") is not None
        ]
        discovered: list[Dict[str, Any]] = []
        for row in classified:
            peer = next((
                candidate for candidate in quality_peers
                if _artifact_target_identity(candidate.get("target"))
                == _artifact_target_identity(row.get("target"))
                and str(candidate.get("sha256") or "") == str(row.get("sha256") or "")
                and _canonical_chip_code(candidate.get("chip_code"))
                == _canonical_chip_code(row.get("chip_code"))
            ), None)
            if peer is None:
                discovered.append(row)
            else:
                discovered.append({**row, **{
                    key: peer[key] for key in (
                        "quality_preflight", "formal_activation_eligible",
                        "delivery_presentation", "hardware_acceptance",
                    ) if key in peer
                }})
        return {
            "ok": True,
            "project_id":project_id,
            "algorithm": {
                "id": algorithm_id,
                "name": algorithm.get("name"),
                "external_product_id": algorithm.get("external_product_id"),
            },
            "version": {
                "id": version_id,
                "version_name": version.get("version_name"),
                "version_no": version.get("version_no") or "",
                "external_algo_version_id": str((publication or {}).get("external_algo_version_id") or ""),
                "external_publish_status": str((publication or {}).get("status") or "").lower(),
                "model_metadata": version.get("model_metadata") or {},
                "label_codes": self._frozen_weight_labels(version),
            },
            "publication": publication,
            "artifacts": weights,
            "weight_delivery_status": "PARTIAL" if any(r.get("review_required") or (r.get("sync_status") not in {"SYNCED",None} and r.get("publish_mapping_status")!="ignored") for r in weights if r.get("included_in_delivery",True)) else str((publication or {}).get("status") or "PENDING"),
            "requires_sync": self.publication_requires_sync(project_id, algorithm, version, publication),
            "discovered": discovered,
            "mapped_artifact_count": len(mapped),
            "blocked_artifact_count": len(blocked),
            "ignored_artifact_count": len(ignored),
            "deferred_conversion_count": len(deferred_conversions),
            "transport_ready": bool(transport["ready"]),
            "transport_issues": list(transport["issues"]),
            "public_base_url_configured": bool(transport["public_base_url"]),
            "model_asset_storage_source_id": str(transport["storage_source_id"] or ""),
            "identity_ready": bool(identity["ready"]),
            "identity_issues": list(identity["issues"]),
            # Only the mandatory original training model gates creation of the
            # ChangLian Version. Optional conversion mappings may be completed later.
            "publish_ready": bool(original_mapped)
            and not original_blocked
            and bool(transport["ready"])
            and bool(identity["ready"]),
            "conversion_active": conversion_active,
        }

    def remote_check(self, project_id: str, algorithm_id: str, version_id: str) -> Dict[str, Any]:
        """Read-only reconciliation of a published version against ChangLian.

        This method never attempts to repair or republish drifted weights. It
        only reads the bounded remote version/weight projection and lets the
        existing reconciliation owner record what is still verifiable.
        """
        algorithm, version = self._algorithm_version(project_id, algorithm_id, version_id)
        publication = self._version_publication(project_id, algorithm, version, create=False)
        if not publication:
            return {
                "ok": True, "checked": False, "reason": "not_published",
                "message": "该版本尚未发布到新畅联，没有可核对的远端交付对象。",
            }
        publication_key = str(publication["publication_key"])
        product_id = str(algorithm.get("external_product_id") or "").strip()
        if not product_id:
            self._mark_remote_check(publication_key, error="EXTERNAL_PRODUCT_ID_MISSING")
            return {
                "ok": False, "checked": False, "reason": "missing_product_identity",
                "error": "本地算法缺少新畅联产品 ID，无法核对远端版本。",
            }
        try:
            client = self._external_client()
            remote_versions = extract_items(client.list_product_versions(product_id))
        except Exception as error:
            self._mark_remote_check(publication_key, error=str(error)[:2000])
            return {
                "ok": False, "checked": False, "reason": "remote_unavailable",
                "error": str(error)[:2000] or "新畅联远端不可达，本次状态保持未核实。",
            }
        result = self.reconcile_published_remote(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
            client=client, remote_versions=remote_versions,
        )
        return {"ok": True, "checked": bool(result.get("checked")), "result": result}

    def send_risk_confirmed_artifact(
        self, *, project_id: str, algorithm_id: str, version_id: str,
        artifact_id: str, confirmation_id: str,
    ) -> Dict[str, Any]:
        """Send exactly one risk-confirmed artifact to an existing ChangLian version.

        Reuses the existing artifact publication idempotency, storage upload,
        mapping validation and ChangLian weight create/edit/recover protocol.
        Never calls whole-version publish, never creates a version, never sends
        other artifacts and never calls any enable endpoint.
        """
        with model_delivery_version_fence(self.data_dir, project_id, algorithm_id, version_id):
            self._assert_external_enabled()
            algorithm, version = self._algorithm_version(project_id, algorithm_id, version_id)
            self._assert_current_external_identity(algorithm, version)
            if (algorithm.get("external_delete_pending") is True or version.get("retired") is True
                    or str(version.get("retirement_status") or "").lower() in {"retired", "retiring"}):
                raise PlatformError("ALGORITHM_VERSION_NOT_PUBLISHABLE", "目标算法版本已退役",
                                    str(version.get("version_name") or version_id),
                                    "禁止向已退役版本发送任何权重。", 409)
            with self.repository.publication_delivery(project_id, algorithm_id, version_id) as reservation:
                result = self._send_risk_confirmed_artifact_reserved(
                    project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                    artifact_id=artifact_id, confirmation_id=confirmation_id,
                    algorithm=algorithm, version=version,
                )
                publication = self.repository.publication(project_id, algorithm_id, version_id)
                if publication and self._has_confirmed_delivery(publication, reservation):
                    self.repository._complete_publication_reservation(
                        project_id, algorithm_id, version_id, reservation, PROVIDER_CHANGLIAN,
                    )
                return result

    def reconcile_risk_confirmed_artifact(
        self, *, project_id: str, algorithm_id: str, version_id: str,
        artifact_id: str, confirmation_id: str,
    ) -> Dict[str, Any]:
        """Read-only reconciliation of one original risk-confirmed send.

        Never uploads, creates, edits or enables a remote weight/version. It
        only queries the existing publication and remote weight identity, then
        confirms local readback if the original payload still matches.
        """
        def pending(code: str, error: str, **extra) -> Dict[str, Any]:
            return {"status": "UNKNOWN", "error_code": code, "error": error[:500],
                    "artifact_id": str(artifact_id), **extra}

        with model_delivery_version_fence(self.data_dir, project_id, algorithm_id, version_id):
            try:
                self._assert_external_enabled()
                algorithm, version = self._algorithm_version(project_id, algorithm_id, version_id)
                self._assert_current_external_identity(algorithm, version)
            except PlatformError as error:
                return pending(str(error.code or "EXTERNAL_WEIGHT_RECONCILIATION_UNAVAILABLE"),
                               str(error.message or error))
            publication = self.repository.publication(project_id, algorithm_id, version_id)
            external_version_id = str((publication or {}).get("external_algo_version_id") or "").strip()
            if (not publication or not external_version_id
                    or str(publication.get("status") or "").upper() not in {"PUBLISHED", "PARTIAL"}):
                return pending("EXTERNAL_SINGLE_WEIGHT_VERSION_UNAVAILABLE",
                               "目标算法版本尚未建立新畅联版本")
            artifact = self.model_assets.repository.get(str(artifact_id or ""))
            if (not artifact or str(artifact.get("project_id")) != project_id
                    or str(artifact.get("algorithm_id")) != algorithm_id
                    or str(artifact.get("version_id")) != version_id
                    or str(artifact.get("target") or "").strip().lower() != "sophon"):
                return pending("EXTERNAL_WEIGHT_ARTIFACT_IDENTITY_MISMATCH",
                               "确认权重不属于当前算法版本")
            metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), Mapping) else {}
            confirmation = metadata.get("risk_confirmation") if isinstance(metadata.get("risk_confirmation"), Mapping) else {}
            if (not str(confirmation_id or "").strip() or not confirmation
                    or str(confirmation.get("confirmation_id") or "") != str(confirmation_id)
                    or str(confirmation.get("artifact_sha256") or "") != str(artifact.get("sha256") or "").lower()
                    or str(confirmation.get("job_id") or "") != str(artifact.get("conversion_job_id") or "")):
                return pending("EXTERNAL_WEIGHT_CONFIRMATION_MISMATCH",
                               "权重确认回执身份不一致")
            mapping_state = self._artifact_mapping_state(artifact)
            mapping = mapping_state.get("mapping") if mapping_state.get("status") == "mapped" else None
            if not mapping:
                return pending(str(mapping_state.get("code") or "EXTERNAL_WEIGHT_MAPPING_REQUIRED"),
                               str(mapping_state.get("detail") or "确认权重尚未完成新畅联映射"))
            provider_mapping = self.repository.artifact_publication(
                str(artifact_id), provider=PROVIDER_CHANGLIAN,
            ) or {}
            if not provider_mapping:
                return pending("EXTERNAL_WEIGHT_RECONCILIATION_UNAVAILABLE",
                               "原产物发布映射尚未落盘，无法只读核对原权重")
            full_metadata = dict(metadata)
            weight_metadata = {key: value for key, value in full_metadata.items()
                               if key in {"image_width", "image_height", "yolo_version", "tags"}}
            uploaded = {
                **artifact, **provider_mapping,
                "model_metadata": full_metadata, "weight_metadata": weight_metadata,
                "compute_platform_id": str(mapping["compute_platform_id"]),
            }
            if not uploaded.get("remote_chip_code"):
                uploaded["remote_chip_code"] = _canonical_chip_code(uploaded.get("chip_code"))
            if not str(uploaded.get("public_url") or "").strip():
                return pending("EXTERNAL_WEIGHT_RECONCILIATION_UNAVAILABLE",
                               "原产物缺少长期访问地址，无法只读核对原权重")
            publication_key = str(publication.get("publication_key") or "")
            own_id = str(provider_mapping.get("external_weight_id") or "").strip()
            with self.repository.publication_delivery(project_id, algorithm_id, version_id) as reservation:
                try:
                    payload = self._weight_payload(uploaded, external_version_id)
                    client = self._external_client()
                    rows = extract_items(client.list_version_weights(external_version_id))
                    if not own_id:
                        own_id = self._recover_weight_from_rows(
                            rows, {**uploaded, "external_algo_version_id": external_version_id},
                        )
                    if not own_id:
                        return pending("EXTERNAL_WEIGHT_RECONCILIATION_PENDING",
                                       "远端尚未唯一确认原权重，保持待核验",
                                       external_algo_version_id=external_version_id,
                                       external_weight_id="")
                    previous_ids = tuple(
                        str(row.get("artifact_id") or "")
                        for row in self._publication_artifacts(publication_key)
                        if str(row.get("external_weight_id") or "") == own_id
                        and str(row.get("artifact_id") or "") != str(artifact_id)
                    )
                    confirmed = self._confirm_weight_readback(
                        uploaded, external_version_id, client, payload, own_id,
                        previous_artifact_ids=previous_ids, rows=rows,
                    )
                except PlatformError as error:
                    return pending(str(error.code or "EXTERNAL_WEIGHT_RECONCILIATION_PENDING"),
                                   str(error.message or error),
                                   external_algo_version_id=external_version_id,
                                   external_weight_id=own_id)
                except Exception as error:  # noqa: BLE001 - read-only uncertainty stays unknown
                    return pending("EXTERNAL_WEIGHT_RECONCILIATION_UNAVAILABLE",
                                   f"{type(error).__name__}: {error}",
                                   external_algo_version_id=external_version_id,
                                   external_weight_id=own_id)
                current = self.repository.publication(project_id, algorithm_id, version_id)
                if current and self._has_confirmed_delivery(current, reservation):
                    self.repository._complete_publication_reservation(
                        project_id, algorithm_id, version_id, reservation, PROVIDER_CHANGLIAN,
                    )
                return {
                    "ok": True, "status": str(confirmed.get("sync_status") or "").upper(),
                    "artifact_id": str(artifact_id), "external_weight_id": own_id,
                    "external_algo_version_id": external_version_id,
                    "artifact_publication": confirmed,
                }

    def _send_risk_confirmed_artifact_reserved(
        self, *, project_id: str, algorithm_id: str, version_id: str,
        artifact_id: str, confirmation_id: str,
        algorithm: Mapping[str, Any], version: Mapping[str, Any],
    ) -> Dict[str, Any]:
        publication = self.repository.publication(project_id, algorithm_id, version_id)
        external_version_id = str((publication or {}).get("external_algo_version_id") or "").strip()
        if (not publication or not external_version_id
                or str(publication.get("status") or "").upper() not in {"PUBLISHED", "PARTIAL"}):
            raise PlatformError(
                "EXTERNAL_SINGLE_WEIGHT_VERSION_UNAVAILABLE",
                "目标算法版本尚未建立新畅联版本，无法只发送单个转换权重",
                str(version.get("version_name") or version_id),
                "保留本次登记产物，不退回整版本发布；请先由既有版本发布流程建立目标版本或等待人工决定。",
                409,
            )
        artifact = self.model_assets.repository.get(str(artifact_id or ""))
        if (not artifact or str(artifact.get("project_id")) != project_id
                or str(artifact.get("algorithm_id")) != algorithm_id
                or str(artifact.get("version_id")) != version_id):
            raise PlatformError("EXTERNAL_WEIGHT_ARTIFACT_IDENTITY_MISMATCH", "确认权重不属于当前算法版本",
                                str(artifact_id), "仅发送本次确认登记的那个 BModel。", 409)
        if str(artifact.get("target") or "").strip().lower() != "sophon":
            raise PlatformError("EXTERNAL_WEIGHT_ARTIFACT_IDENTITY_MISMATCH", "确认权重不是算能 BModel",
                                str(artifact.get("target") or ""), "仅发送本次确认登记的 BModel。", 409)
        metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), dict) else {}
        confirmation = metadata.get("risk_confirmation") if isinstance(metadata.get("risk_confirmation"), dict) else {}
        if (not str(confirmation_id or "").strip() or not confirmation
                or str(confirmation.get("confirmation_id") or "") != str(confirmation_id)
                or str(confirmation.get("artifact_sha256") or "") != str(artifact.get("sha256") or "").lower()):
            raise PlatformError("EXTERNAL_WEIGHT_CONFIRMATION_MISMATCH", "权重确认回执身份不一致",
                                str(artifact_id), "未发送远端写入。", 409)
        if str(confirmation.get("job_id") or "") != str(artifact.get("conversion_job_id") or ""):
            raise PlatformError("EXTERNAL_WEIGHT_CONFIRMATION_MISMATCH", "权重确认回执 job 身份不一致",
                                str(artifact_id), "未发送远端写入。", 409)
        full_metadata = dict(metadata)
        weight_metadata = {key: value for key, value in full_metadata.items()
                           if key in {"image_width", "image_height", "yolo_version", "tags"}}
        artifact = {**artifact, "model_metadata": full_metadata, "weight_metadata": weight_metadata}
        source_path = Path(str(artifact.get("source_path") or ""))
        if source_path.is_symlink() or not source_path.is_file():
            raise PlatformError("EXTERNAL_WEIGHT_ARTIFACT_MISSING", "确认权重文件缺失", str(source_path.name),
                                "保留登记记录，未发送远端写入。", 409)
        from .conversion import file_record
        current_record = file_record(source_path)
        if (current_record["sha256"] != str(artifact.get("sha256") or "").lower()
                or current_record["size_bytes"] != artifact.get("size_bytes")):
            raise PlatformError("EXTERNAL_WEIGHT_ARTIFACT_CHANGED", "确认权重文件摘要已变化",
                                str(source_path.name), "身份变化时禁止发送，未发送远端写入。", 409)
        mapping_state = self._artifact_mapping_state(artifact)
        mapping = mapping_state.get("mapping") if mapping_state.get("status") == "mapped" else None
        if not mapping:
            raise PlatformError(str(mapping_state.get("code") or "EXTERNAL_WEIGHT_MAPPING_REQUIRED"),
                                str(mapping_state.get("detail") or "确认权重尚未完成新畅联映射"),
                                str(artifact_id), str(mapping_state.get("solution") or "请先核验发布映射。"), 409)
        publication_key = str(publication.get("publication_key") or "")
        existing = self.repository.artifact_publication(str(artifact_id), provider=PROVIDER_CHANGLIAN) or {}
        peers = [row for row in self._publication_artifacts(publication_key)
                 if str(row.get("artifact_id") or "") != str(artifact_id)]
        for peer in peers:
            if (self._delivery_key(peer) == self._delivery_key(artifact)
                    and str(peer.get("external_weight_id") or "")):
                raise PlatformError("EXTERNAL_WEIGHT_SLOT_OCCUPIED_BY_OTHER_ARTIFACT",
                                    "同一芯片槽位已有其他权重", str(peer.get("artifact_id") or ""),
                                    "不覆盖相邻权重；保留本次登记产物。", 409)
        stored = self._upload_artifact(artifact, algorithm, version)
        provider_mapping = self.repository.ensure_artifact_publication(
            publication_key, stored, mapping, provider=PROVIDER_CHANGLIAN,
        )
        uploaded = {**stored, **provider_mapping, "compute_platform_id": str(mapping["compute_platform_id"])}
        self._weight_artifact_payload(uploaded)
        self.artifact_url_probe(str(uploaded.get("public_url") or ""))
        client = self._external_client()
        if hasattr(client, "set_audit_context"):
            client.set_audit_context(
                project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                artifact_id=str(artifact_id), external_algo_version_id=external_version_id,
                risk_confirmation_id=str(confirmation_id or ""),
            )
        try:
            synced = self._sync_conversion_weight(
                uploaded, external_version_id, client,
                confirmed_artifact_id=str(artifact_id),
            )
        except PlatformError as error:
            self.repository.patch_artifact_publication(
                str(artifact_id),
                last_error=f"{error.code}: {getattr(error, 'message', str(error))}"[:2000],
            )
            raise
        return {
            "ok": True, "status": str(synced.get("sync_status") or "").upper(),
            "artifact_id": str(artifact_id),
            "external_weight_id": str(synced.get("external_weight_id") or ""),
            "external_algo_version_id": external_version_id,
            "artifact_publication": synced,
        }

    def publish(self, *, project_id: str, algorithm_id: str, version_id: str, automatic: bool = False, request_id: str = "") -> Dict[str, Any]:
        with model_delivery_version_fence(
            self.data_dir, project_id, algorithm_id, version_id,
        ):
            return self._publish_under_version_fence(
                project_id=project_id,
                algorithm_id=algorithm_id,
                version_id=version_id,
                automatic=automatic,
                request_id=request_id,
            )

    def _publish_under_version_fence(self, *, project_id: str, algorithm_id: str, version_id: str, automatic: bool = False, request_id: str = "") -> Dict[str, Any]:
        self._assert_external_enabled()
        algorithm, version = self._algorithm_version(project_id, algorithm_id, version_id)
        self._assert_current_external_identity(algorithm, version)
        if (
            str(version.get("training_status") or "").upper() not in SUCCESSFUL_VERSION_STATUSES
            or version.get("artifact_verified") is not True
        ):
            raise PlatformError(
                "ALGORITHM_VERSION_NOT_PUBLISHABLE",
                "算法版本尚不可发布",
                str(version.get("version_name") or version_id),
                "仅训练成功且模型产物已通过完整性校验的版本可以发布。",
                409,
            )

        self._assert_publish_transport_ready()
        existing = self.repository.publication(project_id, algorithm_id, version_id)
        if existing:
            self._reconcile_version_create(existing, algorithm, version)
            existing = self.repository.publication(project_id, algorithm_id, version_id)
            try:
                self._reconcile_weight_write(existing, self._external_client())
            except PlatformError as error:
                if existing.get("status") != "PARTIAL":
                    raise
                return {
                    "ok": True, "publication": existing,
                    "external_algo_version_id": existing["external_algo_version_id"],
                    "artifacts": self._publication_artifacts(existing["publication_key"]),
                    "deferred_conversions": [], "conversion_failures": [str(error)], "delivery_quality": [],
                }
        if automatic and existing:
            self._assert_publication_reconciled(existing)
            if existing.get("status") != "PUBLISHED" and not self.repository.auto_retry_due(existing):
                return {"ok": True, "skipped": True, "reason": "retry_not_due", "publication": existing}
        with self.repository.publication_delivery(project_id, algorithm_id, version_id) as reservation:
            result = self._publish_reserved(
                project_id, algorithm_id, version_id, algorithm, version,
                automatic=automatic, request_id=request_id,
            )
            publication = self.repository.publication(project_id, algorithm_id, version_id)
            if publication and self._has_confirmed_delivery(publication, reservation):
                self.repository._complete_publication_reservation(
                    project_id, algorithm_id, version_id, reservation, PROVIDER_CHANGLIAN,
                )
            return result

    def _has_confirmed_delivery(self, publication: Mapping[str, Any], reservation) -> bool:
        external_id = str(publication.get("external_algo_version_id") or "")
        if publication.get("status") != "PUBLISHED" or not external_id:
            return False
        key = str(publication["publication_key"])
        store, scope = self.repository._retirement_store(publication["project_id"])
        current = next((row for row in store.reservation_list(
            **scope, algorithm_id=publication["algorithm_id"], unresolved_only=True,
        ) if row["reservation_id"] == reservation["reservation_id"]), None)
        if current is None or current["token"] != reservation["token"]:
            return False
        effects = (current.get("evidence") or current.get("evidence_json") or {}).get("delivery_effects", {})
        artifacts = {artifact["artifact_id"]: artifact for artifact in self._publication_artifacts(key)}
        for effect in effects.values():
            if effect["state"] != "OBSERVED":
                return False
            receipt = effect["observation"]
            if effect["kind"] in {"external_version_create", "external_version_writeback"}:
                if (receipt.get("publication_key"), receipt.get("external_algo_version_id")) != (key, external_id):
                    return False
            elif effect["kind"] in {"weight_create", "weight_edit", "weight_writeback"}:
                artifact = artifacts.get(receipt.get("artifact_id"), {})
                if (artifact.get("sync_status") != "SYNCED" or not receipt.get("external_weight_id")
                        or artifact.get("external_weight_id") != receipt["external_weight_id"]):
                    return False
                metadata = json.loads(str(artifact.get("remote_metadata_json") or "{}"))
                if metadata.get("readback_confirmed") is not True:
                    return False
            elif effect["kind"] == "storage_upload":
                artifact = self.model_assets.repository.get(receipt["artifact_id"])
                if (not artifact or artifact.get("storage_status") != "UPLOADED"
                        or any(artifact.get(field) != receipt[field] for field in ("sha256", "object_key", "size_bytes"))):
                    return False
        for artifact in artifacts.values():
            if (
                _artifact_target_identity(artifact.get("target")) == "training"
                and artifact.get("sync_status") == "SYNCED"
                and artifact.get("storage_status") == "UPLOADED"
                and artifact.get("external_weight_id")
                and all(artifact.get(key) == publication.get(key) for key in ("project_id", "algorithm_id", "version_id"))
            ):
                try:
                    payload = json.loads(str(artifact.get("synced_payload_json") or "{}"))
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload.get("algoVersionId") == external_id and payload.get("filePath") == artifact.get("public_url"):
                    return True
        return False

    def _publish_reserved(
        self, project_id: str, algorithm_id: str, version_id: str,
        algorithm: Mapping[str, Any], version: Mapping[str, Any], *,
        automatic: bool, request_id: str,
    ) -> Dict[str, Any]:
        publication = self._version_publication(
            project_id, algorithm, version, create=True,
        ) or {}
        if request_id:
            publication = self.repository.patch_publication(
                str(publication["publication_key"]),
                last_operation_id=str(request_id)[:200],
                last_requested_at=utc_now(),
            )
        self._assert_publication_reconciled(publication)
        if (
            automatic
            and str(publication.get("status") or "").upper() != "PUBLISHED"
            and not self.repository.auto_retry_due(publication)
        ):
            return {
                "ok": True,
                "skipped": True,
                "reason": "retry_not_due",
                "publication": publication,
            }

        attempts = int(publication.get("attempts") or 0) + 1
        publication = self.repository.patch_publication(
            str(publication["publication_key"]),
            status="PREPARING",
            attempts=attempts,
            last_error="",
        )
        discovered = self.discover_artifacts(project_id, algorithm, version)
        local_assets=self.model_assets._register_version_metadata_under_fence(project_id,algorithm_id,version_id)
        for item in discovered:
            canonical=next((r for r in local_assets if r["target"]==item["target"] and r["sha256"]==item["sha256"] and _canonical_chip_code(r.get("chip_code"))==_canonical_chip_code(item.get("chip_code"))),None)
            if canonical: item["artifact_id"]=canonical["artifact_id"]
        admission_blocked: list[Dict[str, Any]] = []
        admitted_discovered: list[Dict[str, Any]] = []
        from .cambricon_artifact import magicmind_publish_block
        for item in discovered:
            if str(item.get("target") or "").strip().lower() == "cambricon":
                refusal = magicmind_publish_block(item)
                if refusal is not None:
                    admission_blocked.append({
                        **dict(item), "code": refusal[0], "detail": refusal[1],
                        "message": refusal[1],
                        "solution": "历史 .mm_model/.mm 仅保留平台内兼容与下载；仅核验通过的 .magicmind 可按已确认合同发布。",
                        "status_code": 409,
                    })
                    continue
            admitted_discovered.append(item)
        discovered = admitted_discovered
        choices=self._automatic_delivery_choices(version,discovered)
        version={**version,"_automatic_delivery_choices":choices}
        original_selected: list[tuple[Dict[str, Any], Dict[str, Any]]] = []
        original_blocked: list[Dict[str, Any]] = []
        conversion_selected: list[tuple[Dict[str, Any], Dict[str, Any]]] = []
        deferred_conversions: list[Dict[str, Any]] = list(admission_blocked)

        for item in discovered:
            target = str(item.get("target") or "")
            if target.lower() == "cambricon":
                from .cambricon_artifact import magicmind_publish_block
                refusal = magicmind_publish_block(item)
                if refusal is not None:
                    deferred_conversions.append({
                        **dict(item), "code": refusal[0], "detail": refusal[1],
                        "message": refusal[1], "solution": "历史 .mm_model/.mm 仅保留平台内兼容与下载；仅核验通过的 .magicmind 可按已确认合同发布。",
                        "status_code": 409,
                    })
                    continue
            state = self._artifact_mapping_state(item)
            is_original = _artifact_target_identity(target) == "training"
            if state.get("mapping"):
                if is_original:
                    original_selected.append((item, state["mapping"]))
                else:
                    conversion_selected.append((item, state["mapping"]))
                continue
            if state.get("status") != "blocked":
                continue
            row = {
                **dict(item),
                "detail": state.get("detail") or "",
                "code": state.get("code") or "",
                "message": state.get("message") or "",
                "solution": state.get("solution") or "",
                "status_code": state.get("status_code") or 409,
            }
            if is_original:
                original_blocked.append(row)
            else:
                deferred_conversions.append(row)

        if not any(_artifact_target_identity(item.get("target")) == "training" for item in discovered):
            self.repository.patch_publication(
                str(publication["publication_key"]),
                status="FAILED",
                last_error="训练原始模型产物不存在",
            )
            raise PlatformError(
                "ORIGINAL_MODEL_ARTIFACT_REQUIRED",
                "训练原始模型产物不存在",
                str(version.get("version_name") or version_id),
                "训练成功版本必须先保留可发布的原始模型，再追加 ONNX/RKNN 等转换权重。",
                409,
            )

        if original_blocked or not original_selected:
            row = original_blocked[0] if original_blocked else {}
            message = str(row.get("message") or "原始训练模型尚未配置畅联云算力环境")
            detail = str(row.get("detail") or "original 缺少 computePlatformId 映射")
            solution = str(
                row.get("solution")
                or "请只补齐 original 的通用算力环境映射；chipCode 对 original 可留空。"
            )
            self.repository.patch_publication(
                str(publication["publication_key"]),
                status="BLOCKED_CONFIG",
                last_error=message[:2000],
            )
            raise PlatformError(
                str(row.get("code") or "ORIGINAL_MODEL_MAPPING_INCOMPLETE"),
                message,
                detail,
                solution,
                int(row.get("status_code") or 409),
            )

        def prepare_artifact(
            item: Mapping[str, Any],
            mapping: Mapping[str, Any],
            *,
            config_blocking: bool,
        ) -> Dict[str, Any]:
            self._assert_external_enabled()
            try:
                stored = self._upload_artifact(item, algorithm, version)
                provider_mapping = self.repository.ensure_artifact_publication(
                    str(publication["publication_key"]),
                    stored,
                    mapping,
                    provider=PROVIDER_CHANGLIAN,
                )
                uploaded = {**stored, **provider_mapping}
                self._weight_artifact_payload(uploaded)
                self.artifact_url_probe(str(uploaded.get("public_url") or ""))
                return uploaded
            except PlatformError as error:
                if (
                    config_blocking
                    and str(getattr(error, "code", "") or "")
                    == "EXTERNAL_WEIGHT_CONTRACT_INCOMPLETE"
                ):
                    self.repository.patch_publication(
                        str(publication["publication_key"]),
                        status="BLOCKED_CONFIG",
                        last_error=str(getattr(error, "message", "") or error)[:2000],
                    )
                else:
                    self.repository.patch_publication(
                        str(publication["publication_key"]),
                        status="FAILED",
                        last_error=str(getattr(error, "message", "") or error)[:2000],
                    )
                raise
            except Exception as error:
                self.repository.patch_publication(
                    str(publication["publication_key"]),
                    status="FAILED",
                    last_error=str(error)[:2000],
                )
                raise PlatformError(
                    "MODEL_ARTIFACT_UPLOAD_FAILED",
                    "算法产物上传失败",
                    str(error),
                    "请检查“存储配置 → 算法与转换结果存储”的 OSS 连接、凭据和长期访问地址；修复后重新同步。",
                    502,
                ) from error

        # Mandatory phase: original must be deliverable before creating a remote
        # Version, preventing an empty Version while allowing optional conversions
        # to arrive later.
        original_item, original_mapping = original_selected[0]
        original_uploaded = prepare_artifact(
            original_item,
            original_mapping,
            config_blocking=True,
        )
        self._assert_artifact_publications_reconciled(
            str(publication["publication_key"])
        )

        client = self._external_client()
        if hasattr(client, "set_audit_context"):
            client.set_audit_context(
                project_id=project_id,
                algorithm_id=algorithm_id,
                version_id=version_id,
                external_product_id=str(algorithm.get("external_product_id") or ""),
                external_analysis_id=str(version.get("external_analysis_id") or ""),
            )
        external_version_id = self._ensure_external_version(
            publication, algorithm, version, client,
        )

        try:
            if hasattr(client, "set_audit_context"):
                client.set_audit_context(
                    artifact_id=str(original_uploaded.get("artifact_id") or ""),
                    external_algo_version_id=external_version_id,
                )
            self._sync_weight(original_uploaded, external_version_id, client)
        except Exception as error:
            self.repository.patch_publication(
                str(publication["publication_key"]),
                status="FAILED",
                last_error=str(getattr(error, "message", "") or error)[:2000],
            )
            raise

        # The user-visible ChangLian Version is now complete at its minimum
        # contract: Version + original Weight + durable filePath.
        publication = self.repository.patch_publication(
            str(publication["publication_key"]),
            status="PUBLISHED",
            last_error="",
            published_at=utc_now(),
        )

        conversion_failures: list[str] = []
        config_blocked_conversions: list[str] = []
        for item, mapping in conversion_selected:
            uploaded: Dict[str, Any] | None = None
            try:
                peers=self._publication_artifacts(str(publication["publication_key"]))
                local=next((r for r in local_assets if r.get("target")==item.get("target") and r.get("sha256")==item.get("sha256") and _canonical_chip_code(r.get("chip_code"))==_canonical_chip_code(item.get("chip_code"))),{})
                same=next((r for r in peers if r.get("artifact_id")==local.get("artifact_id")),{})
                evidence={r["artifact_id"]:r for r in local_assets}
                evidence.update({r["artifact_id"]:r for r in peers})
                plan=self._artifact_review({**item,**local,**same},version,list(evidence.values()))
                if plan.get("requested_artifact_id") and plan["requested_artifact_id"]!=local.get("artifact_id"):
                    continue  # Historical asset is retained; it is outside the requested delivery.
                if plan["review_required"]:
                    reason=(choices.get(self._delivery_key(item),{}).get("code") or "EXTERNAL_WEIGHT_IDENTITY_UNCONFIRMED")+": "+(plan["reason"] or "身份未确认")
                    if not same.get("external_weight_id") and local:
                        pending=self.repository.ensure_artifact_publication(str(publication["publication_key"]),local,mapping)
                        self.repository.patch_artifact_publication(pending["artifact_id"],sync_status="UNKNOWN",last_error=reason)
                    conversion_failures.append(f"{item.get('target')}: {reason}；无法安全自动确定，不执行远端写入")
                    continue
                stored = self._upload_artifact(item, algorithm, version)
                existing=self.repository.artifact_publication(stored["artifact_id"]) or {}
                registration_mapping=dict(mapping)
                if existing.get("external_weight_id") and existing.get("compute_platform_id")!=mapping.get("compute_platform_id"):
                    # Preserve the old persisted mapping until remote identity and
                    # a real parent/child relationship have been verified by sync.
                    registration_mapping["compute_platform_id"]=existing["compute_platform_id"]
                provider_mapping = self.repository.ensure_artifact_publication(
                    str(publication["publication_key"]),
                    stored,
                    registration_mapping,
                    provider=PROVIDER_CHANGLIAN,
                )
                uploaded = {**stored, **provider_mapping,"compute_platform_id":str(mapping["compute_platform_id"])}
                selection=choices.get(self._delivery_key(item)) or {}
                self._record_automatic_delivery(project_id,algorithm_id,version_id,uploaded,{**selection,"artifact_id":stored["artifact_id"]})
                self._weight_artifact_payload(uploaded)
                self.artifact_url_probe(str(uploaded.get("public_url") or ""))
                if hasattr(client, "set_audit_context"):
                    client.set_audit_context(
                        artifact_id=str(uploaded.get("artifact_id") or ""),
                        external_algo_version_id=external_version_id,
                    )
                self._sync_weight(uploaded, external_version_id, client)
            except PlatformError as error:
                code = str(getattr(error, "code", "") or "")
                label = f"{item.get('target') or '-'} / {item.get('file_name') or '-'}"
                if code == "EXTERNAL_WEIGHT_CONTRACT_INCOMPLETE":
                    config_blocked_conversions.append(
                        f"{label}: {getattr(error, 'message', str(error))}"
                    )
                    if uploaded and uploaded.get("artifact_id"):
                        self.repository.patch_artifact_publication(
                            str(uploaded["artifact_id"]),
                            provider=PROVIDER_CHANGLIAN,
                            sync_status="BLOCKED_CONFIG",
                            last_error=str(getattr(error, "message", "") or error)[:2000],
                        )
                else:
                    if uploaded and uploaded.get("artifact_id"):
                        self.repository.patch_artifact_publication(str(uploaded["artifact_id"]),last_error=f"{code}: {getattr(error, 'message', str(error))}")
                    conversion_failures.append(
                        f"{label}: {getattr(error, 'message', str(error))}"
                    )
            except Exception as error:
                conversion_failures.append(
                    f"{item.get('target') or '-'} / {item.get('file_name') or '-'}: {error}"
                )

        if conversion_failures:
            publication = self.repository.patch_publication(
                str(publication["publication_key"]),
                status="PARTIAL",
                last_error="；".join(conversion_failures)[:2000],
            )
        else:
            publication = self.repository.patch_publication(
                str(publication["publication_key"]),
                status="PUBLISHED",
                last_error="",
                published_at=str(publication.get("published_at") or utc_now()),
                remote_checked_at=utc_now(),
                remote_check_error="",
            )

        deferred = [
            f"{row.get('target') or '-'} / {row.get('file_name') or '-'}: "
            f"{str(row.get('code') or '') + ': ' if row.get('code') else ''}"
            f"{row.get('detail') or '尚未配置发布映射'}"
            for row in deferred_conversions
        ]
        deferred.extend(config_blocked_conversions)
        return {
            "ok": True,
            "publication": publication,
            "external_algo_version_id": external_version_id,
            "artifacts": self._publication_artifacts(str(publication["publication_key"])),
            "deferred_conversions": deferred,
            "conversion_failures": conversion_failures,
            # Read-only delivery quality preflight consumed by the formal publish
            # path: unverified conversions stay deliverable as attachments but are
            # never presented here as formal activation or hardware acceptance.
            "delivery_quality": [
                {"artifact_id": str(item.get("artifact_id") or ""),
                 **delivery_artifact_quality_preflight(self.data_dir, item)}
                for item in discovered
            ],
        }

    def publication_requires_sync(
        self,
        project_id: str,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
        publication: Mapping[str, Any] | None,
    ) -> bool:
        publication = self._version_publication(
            project_id, algorithm, version, create=False,
        )
        if not publication:
            return True
        status = str(publication.get("status") or "").upper()
        if status == "BLOCKED_CONFIG":
            return False
        if status not in {"PUBLISHED","PARTIAL"} and not (status=="UNKNOWN" and publication.get("external_algo_version_id")):
            return True

        publication_key = str(publication.get("publication_key") or "")
        stored = {
            str(row.get("artifact_id") or ""): row
            for row in self._publication_artifacts(publication_key)
        }
        discovered=self.discover_artifacts(project_id,algorithm,version)
        choices=self._automatic_delivery_choices(version,discovered)
        version={**version,"_automatic_delivery_choices":choices}
        for item in discovered:
            choice=choices.get(self._delivery_key(item)) or {}
            if choice.get("error") or (choice.get("artifact_id") and choice["artifact_id"]!=item["artifact_id"]): continue
            if any(self._delivery_key(peer)==self._delivery_key(item) and self._unconfirmed_weight_write(peer) for peer in stored.values()):
                return False
            target = str(item.get("target") or "")
            if target.lower() == "cambricon":
                from .cambricon_artifact import magicmind_publish_block
                if magicmind_publish_block(item) is not None:
                    continue
            is_original = _artifact_target_identity(target) == "training"
            mapping_state = self._artifact_mapping_state(item)
            if mapping_state.get("status") == "ignored":
                continue
            if mapping_state.get("status") == "blocked":
                # Missing optional conversion mappings are deferred, not retried.
                # If config later supplies a mapping, this branch becomes mapped
                # and the artifact is automatically appended to the same Version.
                if is_original:
                    return True
                continue

            artifact_id = str(item.get("artifact_id") or "")
            current = stored.get(artifact_id)
            if current is None:
                current = next((
                    row for row in stored.values()
                    if _artifact_target_identity(row.get("target"))
                    == _artifact_target_identity(item.get("target"))
                    and str(row.get("sha256") or "").strip().lower()
                    == str(item.get("sha256") or "").strip().lower()
                    and str(row.get("chip_code") or "").strip().lower()
                    == str(item.get("chip_code") or "").strip().lower()
                ), None)
            if current and str(current.get("sync_status") or "").upper() == "BLOCKED_CONFIG":
                continue
            if current and self._artifact_review(current,version,list(stored.values()))["review_required"]:
                continue
            if current and str(current.get("sync_status") or "").upper()=="UNKNOWN":
                if str(current.get("last_error") or "").startswith(("EXTERNAL_WEIGHT_REPLACEMENT_REVIEW_REQUIRED:","EXTERNAL_WEIGHT_RECOVERY_AMBIGUOUS:")): return True
                continue
            if not current or str(current.get("sync_status") or "").upper() != "SYNCED":
                return True

            mapping = mapping_state.get("mapping") or {}
            expected_compute_platform_id = str(mapping.get("compute_platform_id") or "")
            expected_chip_code = _canonical_chip_code(
                item.get("chip_code") or mapping.get("chip_code") or ""
            )
            if (
                str(current.get("file_name") or "") != str(item.get("file_name") or "")
                or str(current.get("compute_platform_id") or "") != expected_compute_platform_id
                or _canonical_chip_code(current.get("remote_chip_code") or "") != expected_chip_code
            ):
                return True
            model_asset = self.model_assets.repository.get(
                str(current.get("artifact_id") or artifact_id)
            )
            if not model_asset or str(model_asset.get("storage_status") or "").upper() != "UPLOADED":
                return True
            expected_public_url = self.model_assets.public_url(model_asset)
            if not expected_public_url or str(current.get("public_url") or "") != expected_public_url:
                return True
            expected_payload = self._weight_payload({
                **current, 'file_name': item['file_name'], 'size_bytes': item['size_bytes'],
                'sha256': item['sha256'], 'metadata': {**item['weight_metadata'],
                    **({'label_validation_status':'CONFLICT'} if (model_asset.get('metadata') or {}).get('label_validation_status')=='CONFLICT' else {})},
                'compute_platform_id': expected_compute_platform_id, 'remote_chip_code': expected_chip_code,
                'public_url': expected_public_url,
            }, str(publication.get('external_algo_version_id') or ''))
            confirmed = json.loads(str(current.get('synced_payload_json') or '{}'))
            if any(confirmed.get(key) != value for key, value in expected_payload.items()):
                return True
        return False

    def delete_version_for_rollback(
        self,
        *,
        project_id: str,
        algorithm: Mapping[str, Any],
        version: Mapping[str, Any],
    ) -> Dict[str, Any]:
        if (
            str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL
            or str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN
        ):
            return {"required": False, "status": "local_only", "external_algo_version_id": ""}

        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        publication = self._version_publication(
            project_id, algorithm, version, create=False,
        )
        if publication:
            self._assert_publication_reconciled(publication)
        external_version_id = str(
            (publication or {}).get("external_algo_version_id") or ""
        ).strip()
        client = self._external_client()
        if hasattr(client, "set_audit_context"):
            client.set_audit_context(
                project_id=project_id,
                algorithm_id=algorithm_id,
                version_id=version_id,
                external_product_id=str(algorithm.get("external_product_id") or ""),
                external_analysis_id=str(version.get("external_analysis_id") or algorithm.get("external_analysis_id") or ""),
                external_algo_version_id=external_version_id,
            )

        if not external_version_id:
            product_id = str(algorithm.get("external_product_id") or "")
            version_name = str(version.get("version_name") or version_id)
            version_no = str(version.get("version_no") or "").strip()
            analysis_id = str(version.get("external_analysis_id") or algorithm.get("external_analysis_id") or "")
            try:
                external_version_id = self._recover_external_version(
                    client,
                    product_id,
                    version_name,
                    version_no,
                    analysis_id=analysis_id,
                )
            except PlatformError as error:
                raise PlatformError(
                    "EXTERNAL_VERSION_DELETE_AMBIGUOUS",
                    "无法唯一确认要删除的新畅联算法版本，已停止本地删除",
                    str(error),
                    "请先在新畅联核对 versionName、可用的 versionNo 和 analysisId；versionNo 为空时必须由 versionName + analysisId 唯一确认，平台不会猜测或只删除本地记录。",
                    409,
                ) from error

            if not external_version_id:
                return {"required": True, "status": "not_present", "external_algo_version_id": ""}

        try:
            client.version_remove([external_version_id])
        except Exception as error:
            product_id = str(algorithm.get("external_product_id") or "")
            recovered_deleted = False
            try:
                rows = extract_items(client.list_product_versions(product_id))
                recovered_deleted = all(
                    str(
                        row.get("algoVersionId")
                        or row.get("algorithmVersionId")
                        or row.get("versionId")
                        or row.get("id")
                        or ""
                    ) != external_version_id
                    for row in rows
                    if isinstance(row, Mapping)
                )
            except Exception:
                recovered_deleted = False
            if not recovered_deleted:
                raise PlatformError(
                    "EXTERNAL_VERSION_DELETE_FAILED",
                    "新畅联算法版本删除结果无法确认，已停止本地删除",
                    str(error),
                    "平台不会只删除本地版本。请检查新畅联删除接口和版本列表后重试。",
                    502,
                ) from error

        if publication:
            try:
                self.repository.patch_publication(
                    str(publication["publication_key"]),
                    status="DELETED",
                    last_error="",
                )
            except Exception:
                pass
        return {
            "required": True,
            "status": "deleted",
            "external_algo_version_id": external_version_id,
        }

    def _mark_remote_check(
        self,
        publication_key: str,
        *,
        error: str = "",
    ) -> Dict[str, Any]:
        return self.repository.patch_publication(
            publication_key,
            remote_checked_at=utc_now(),
            remote_check_error=str(error or "")[:2000],
        )

    def reconcile_published_remote(
        self,
        *,
        project_id: str,
        algorithm_id: str,
        version_id: str,
        client: PublishingChangLianClient,
        remote_versions: Iterable[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Reconcile one published Version using bounded provider snapshots.

        This method never creates/edits remote data. It only downgrades stale
        local provider mappings so the existing publish owner can repair them.
        """
        with model_delivery_version_fence(
            self.data_dir, project_id, algorithm_id, version_id,
        ):
            publication = self.repository.publication(project_id, algorithm_id, version_id)
            recovered = 0
            if publication is not None:
                try:
                    recovered = self._reconcile_weight_write(publication, client)
                except PlatformError as error:
                    return {"checked": False, "drifted": 0, "blocked": True, "reason": error.code, "error": str(error)}
            return self._reconcile_remote_snapshot(project_id, algorithm_id, version_id, client, remote_versions, recovered)

    def _reconcile_remote_snapshot(self, project_id, algorithm_id, version_id, client, remote_versions, recovered):
        with self.repository.publication_reconciliation(project_id, algorithm_id, version_id):
            algorithm, version = self._algorithm_version(
                project_id, algorithm_id, version_id,
            )
            publication = self._version_publication(
                project_id, algorithm, version, create=False,
            )
            if (
                not publication
                or str(publication.get("status") or "").upper() not in {"PUBLISHED","PARTIAL","UNKNOWN"}
                or not str(publication.get("external_algo_version_id") or "").strip()
            ):
                return {"checked": False, "drifted": 0, "reason": "not_published"}

            publication_key = str(publication["publication_key"])
            external_version_id = str(publication["external_algo_version_id"]).strip()
            product_id = str(algorithm.get("external_product_id") or "").strip()
            analysis_id = str(version.get("external_analysis_id") or "").strip()
            version_name = str(version.get("version_name") or version_id).strip()
            version_no = str(version.get("version_no") or "").strip()
            version_rows = [
                dict(row) for row in remote_versions if isinstance(row, Mapping)
            ]
            ids = {
                str(
                    row.get("algoVersionId")
                    or row.get("algorithmVersionId")
                    or row.get("versionId")
                    or row.get("id")
                    or ""
                ).strip()
                for row in version_rows
            }
            ids.discard("")

            if external_version_id not in ids:
                try:
                    recovered_version_id = self._remote_version_match(
                        version_rows,
                        version_name,
                        version_no,
                        analysis_id=analysis_id,
                        product_id=product_id,
                    )
                except PlatformError as error:
                    self.repository.patch_publication(
                        publication_key,
                        status="UNKNOWN",
                        last_error=str(error)[:2000],
                        remote_checked_at=utc_now(),
                        remote_check_error=str(error)[:2000],
                    )
                    return {"checked": True, "drifted": 0, "blocked": True, "reason": "version_ambiguous"}

                mappings = self.repository.artifact_publications(
                    publication_key, provider=PROVIDER_CHANGLIAN,
                )
                for mapping in mappings:
                    self.repository.patch_artifact_publication(
                        str(mapping["artifact_id"]),
                        provider=PROVIDER_CHANGLIAN,
                        external_weight_id="",
                        sync_status="PENDING",
                        last_error="REMOTE_VERSION_RECONCILE: 远端 Version 身份已变化，Weight 需重新对账",
                    )
                self.repository.patch_publication(
                    publication_key,
                    external_algo_version_id=str(recovered_version_id or ""),
                    status="PENDING",
                    last_error=(
                        "REMOTE_VERSION_REBOUND"
                        if recovered_version_id
                        else "REMOTE_VERSION_MISSING"
                    ),
                    remote_checked_at=utc_now(),
                    remote_check_error="",
                )
                return {
                    "checked": True,
                    "drifted": max(1, len(mappings)),
                    "reason": "version_rebound" if recovered_version_id else "version_missing",
                }

            try:
                weight_rows = extract_items(client.list_version_weights(external_version_id))
            except Exception as error:
                self._mark_remote_check(publication_key, error=str(error))
                return {
                    "checked": False,
                    "drifted": 0,
                    "reason": "weight_query_failed",
                    "error": str(error)[:1000],
                }

            remote_by_id = {
                self._remote_weight_id(row): row
                for row in weight_rows
                if self._remote_weight_id(row)
            }
            drifted = recovered
            blocked = False
            blocked_errors: list[str] = []
            discovered = self.discover_artifacts(project_id, algorithm, version)
            for pending in self._publication_artifacts(publication_key):
                if pending.get("sync_status")!="UNKNOWN": continue
                observation=json.loads(str(pending.get("remote_metadata_json") or "{}"))
                try:
                    weight_id=str(pending.get("external_weight_id") or self._recover_weight_from_rows(weight_rows,{**pending,"external_algo_version_id":external_version_id}))
                    if not weight_id: continue
                    self._confirm_weight_readback(pending,external_version_id,client,self._weight_payload(pending,external_version_id),weight_id,
                        previous_artifact_ids=tuple(observation.get("artifact_ids") or ()),rows=weight_rows)
                    drifted+=1
                except PlatformError as error:
                    self.repository.patch_artifact_publication(pending["artifact_id"],last_error=str(error))
            if drifted:
                active=self._publication_artifacts(publication_key)
                included=[r for r in active if not self._delivery_selection(version,r) or self._delivery_selection(version,r).get("artifact_id")==r["artifact_id"]]
                if included and all(r.get("sync_status")=="SYNCED" for r in included):
                    self.repository.patch_publication(publication_key,status="PUBLISHED",last_error="")
            for artifact in self._publication_artifacts(publication_key):
                if str(artifact.get("sync_status") or "").upper() != "SYNCED":
                    continue
                weight_id = str(artifact.get("external_weight_id") or "").strip()
                if not weight_id:
                    self.repository.patch_artifact_publication(
                        str(artifact["artifact_id"]),
                        provider=PROVIDER_CHANGLIAN,
                        sync_status="PENDING",
                        last_error="REMOTE_WEIGHT_ID_MISSING: 本地 SYNCED 映射缺少 weightId",
                    )
                    drifted += 1
                    continue
                remote = remote_by_id.get(weight_id)
                if remote is not None:
                    current_facts = next((item for item in discovered if item['target'] == artifact.get('target')
                        and item['sha256'] == artifact.get('sha256') and _canonical_chip_code(item['chip_code']) == _canonical_chip_code(artifact.get('chip_code'))), None)
                    if current_facts is None:
                        continue
                    if self._recover_weight_from_rows(weight_rows, artifact) == weight_id:
                        self.repository.patch_artifact_publication(str(artifact['artifact_id']),
                            remote_metadata_json=json.dumps({**json.loads(str(artifact.get('remote_metadata_json') or '{}')), 'weight_id':weight_id, 'readback_confirmed':True, 'tags_present':'tags' in remote,
                                'tags':remote.get('tags'), 'checked_at':utc_now(), 'source':'listByVersion'}, ensure_ascii=False))
                    artifact = {**artifact, 'metadata': {**current_facts['weight_metadata'],
                        **({'label_validation_status':'CONFLICT'} if (artifact.get('metadata') or {}).get('label_validation_status')=='CONFLICT' else {})}}
                    if not self._remote_weight_contract_matches(
                        remote, artifact, weight_id=weight_id,
                        confirmed_payload=json.loads(str(artifact.get('synced_payload_json') or '{}')),
                    ):
                        self.repository.patch_artifact_publication(
                            str(artifact["artifact_id"]),
                            provider=PROVIDER_CHANGLIAN,
                            sync_status="PENDING",
                            last_error="REMOTE_WEIGHT_DRIFT: 远端 Weight 字段与 canonical delivery contract 不一致",
                        )
                        drifted += 1
                    continue

                try:
                    recovered_weight_id = self._recover_weight_from_rows(
                        weight_rows, artifact,
                    )
                except PlatformError as error:
                    self.repository.patch_artifact_publication(
                        str(artifact["artifact_id"]),
                        provider=PROVIDER_CHANGLIAN,
                        sync_status="UNKNOWN",
                        last_error=str(error)[:2000],
                    )
                    blocked = True
                    blocked_errors.append(str(error))
                    continue
                self.repository.patch_artifact_publication(
                    str(artifact["artifact_id"]),
                    provider=PROVIDER_CHANGLIAN,
                    external_weight_id=str(recovered_weight_id or ""),
                    sync_status="PENDING",
                    last_error=(
                        "REMOTE_WEIGHT_REBOUND: 已发现同一 canonical Weight 的新远端 ID"
                        if recovered_weight_id
                        else "REMOTE_WEIGHT_MISSING: 远端 Version 下已不存在该 canonical Weight"
                    ),
                )
                drifted += 1

            if blocked:
                self.repository.patch_publication(
                    publication_key,
                    status="UNKNOWN",
                    last_error=(
                        "REMOTE_WEIGHT_RECONCILIATION_AMBIGUOUS: "
                        + "；".join(blocked_errors)
                    )[:2000],
                    remote_checked_at=utc_now(),
                    remote_check_error="",
                )
            else:
                self._mark_remote_check(publication_key)
            return {
                "checked": True,
                "drifted": drifted,
                "blocked": blocked,
                "reason": "blocked" if blocked else ("drift" if drifted else "in_sync"),
            }

    def auto_publish_ready(self) -> bool:
        external = self.external_repository.config()
        model_storage = self.model_assets.repository.config()
        source_id = str(model_storage.get("storage_source_id") or "").strip()
        source = self.storage_sources_factory().get(source_id) if source_id else None
        return bool(
            str(external.get("mode") or "local") == "external"
            and bool(external.get("auto_publish_enabled"))
            and source_id
            and source is not None
            and str(source.config.get("public_base_url") or "").strip()
        )

    def run_auto_publish_once(self) -> Dict[str, int]:
        summary = {
            "checked": 0,
            "published": 0,
            "skipped": 0,
            "failed": 0,
            "remote_reconciled": 0,
            "remote_drifted": 0,
            "remote_reconcile_failed": 0,
        }
        if not self.auto_publish_ready():
            return summary
        projects = _json_load(self.data_dir / "projects.json", [])
        if not isinstance(projects, list):
            return summary

        remote_budget = DEFAULT_REMOTE_RECONCILE_BATCH
        client: PublishingChangLianClient | None = None
        version_cache: dict[str, list[Dict[str, Any]] | Exception] = {}

        for project in projects:
            project_id = str(project.get("id") or "") if isinstance(project, dict) else ""
            if not project_id:
                continue
            for algorithm in list_algorithms(self.algorithms_file(project_id)):
                if str(algorithm.get("source_type") or "").upper() != SOURCE_EXTERNAL or str(algorithm.get("provider_type") or "").upper() != PROVIDER_CHANGLIAN:
                    continue
                for version in algorithm.get("versions") or []:
                    if (
                        str(version.get("training_status") or "").upper() not in SUCCESSFUL_VERSION_STATUSES
                        or version.get("artifact_verified") is not True
                    ):
                        continue
                    if not version.get("external_publish_requested_at"):
                        try:
                            version = update_algorithm_version(
                                self.algorithms_file(project_id),
                                str(algorithm.get("id") or ""),
                                str(version.get("id") or ""),
                                {"external_publish_requested_at": utc_now()},
                                now=utc_now(),
                            )
                        except Exception:
                            pass

                    summary["checked"] += 1
                    publication = self._version_publication(
                        project_id, algorithm, version, create=False,
                    )
                    needs_sync = self.publication_requires_sync(
                        project_id, algorithm, version, publication,
                    )

                    if (
                        not needs_sync
                        and remote_budget > 0
                        and publication
                        and self.repository.remote_reconcile_due(publication)
                    ):
                        product_id = str(algorithm.get("external_product_id") or "").strip()
                        if client is None:
                            try:
                                client = self._external_client()
                            except Exception as error:
                                client = None
                                version_cache[product_id] = error
                        if product_id not in version_cache and client is not None:
                            try:
                                version_cache[product_id] = extract_items(
                                    client.list_product_versions(product_id)
                                )
                            except Exception as error:
                                version_cache[product_id] = error

                        remote_budget -= 1
                        cached = version_cache.get(product_id)
                        if isinstance(cached, Exception) or client is None:
                            error = cached if isinstance(cached, Exception) else RuntimeError("external client unavailable")
                            self.repository.patch_publication(
                                str(publication["publication_key"]),
                                remote_checked_at=utc_now(),
                                remote_check_error=str(error)[:2000],
                            )
                            summary["remote_reconcile_failed"] += 1
                        else:
                            try:
                                reconciled = self.reconcile_published_remote(
                                    project_id=project_id,
                                    algorithm_id=str(algorithm.get("id") or ""),
                                    version_id=str(version.get("id") or ""),
                                    client=client,
                                    remote_versions=list(cached or []),
                                )
                                summary["remote_reconciled"] += int(bool(reconciled.get("checked")))
                                drifted = int(reconciled.get("drifted") or 0)
                                summary["remote_drifted"] += drifted
                                if reconciled.get("error"):
                                    summary["remote_reconcile_failed"] += 1
                                needs_sync = drifted > 0 and not bool(reconciled.get("blocked"))
                            except Exception:
                                summary["remote_reconcile_failed"] += 1
                                needs_sync = False

                    if not needs_sync:
                        summary["skipped"] += 1
                        continue
                    try:
                        result = self.publish(
                            project_id=project_id,
                            algorithm_id=str(algorithm.get("id") or ""),
                            version_id=str(version.get("id") or ""),
                            automatic=True,
                        )
                        if result.get("skipped"):
                            summary["skipped"] += 1
                        else:
                            summary["published"] += 1
                    except Exception:
                        summary["failed"] += 1
        return summary

    @staticmethod
    def _verify_download_object_identity(artifact: Mapping[str, Any], provider, object_key: str) -> None:
        expected_sha = str(artifact.get("sha256") or artifact.get("source_sha256") or "").strip().lower()
        try:
            expected_size = int(artifact.get("size_bytes"))
        except (TypeError, ValueError):
            expected_size = 0
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha) or expected_size <= 0 or not object_key:
            raise PlatformError(
                "MODEL_ARTIFACT_IDENTITY_INCOMPLETE",
                "模型对象下载身份不完整",
                str(artifact.get("artifact_id") or artifact.get("file_name") or ""),
                "请重新登记并上传模型资产。",
                409,
            )
        try:
            meta = provider.stat(object_key)
        except Exception as error:
            raise PlatformError(
                "MODEL_ARTIFACT_OBJECT_UNAVAILABLE",
                "模型对象不存在或不可读取",
                str(error)[:500],
                "请检查存储连接或重新上传模型资产。",
                409,
            ) from error
        size = int(getattr(meta, "size_bytes", 0) or 0)
        if size != expected_size:
            raise PlatformError(
                "MODEL_ARTIFACT_OBJECT_IDENTITY_CHANGED",
                "模型对象字节大小与登记身份不一致",
                f"expected={expected_size}, actual={size}, object={object_key}",
                "禁止下载已变化的对象；请核对原模型来源并重新上传。",
                409,
            )
        actual_sha = str(getattr(meta, "sha256", "") or "").strip().lower()
        metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), Mapping) else {}
        trusted_remote = metadata.get("object_identity_verified") is True
        if actual_sha:
            if actual_sha != expected_sha:
                raise PlatformError(
                    "MODEL_ARTIFACT_OBJECT_IDENTITY_CHANGED",
                    "模型对象 SHA256 与登记身份不一致",
                    f"expected={expected_sha}, actual={actual_sha}, object={object_key}",
                    "禁止下载已变化的对象；请核对原模型来源并重新上传。",
                    409,
                )
        elif not trusted_remote:
            raise PlatformError(
                "MODEL_ARTIFACT_OBJECT_IDENTITY_UNVERIFIED",
                "模型对象缺少可核验的字节身份证据",
                f"object={object_key}",
                "请使用带 SHA256 证据的存储源或重新登记模型资产。",
                409,
            )

    def download(self, artifact_id: str):
        artifact = self.model_assets.repository.get(artifact_id)
        if artifact is not None and str(artifact.get("storage_status") or "").upper() == "UPLOADED":
            _row, provider = self.model_assets.download(artifact_id)
            object_key = str(artifact["object_key"])
            filename = str(artifact.get("file_name") or "model.bin").replace('"', "")
        else:
            artifact = self.repository.legacy_artifact(artifact_id)
            if artifact is None or str(artifact.get("upload_status") or "").upper() != "UPLOADED":
                raise PlatformError("MODEL_ARTIFACT_NOT_FOUND", "模型制品不存在或尚未上传", artifact_id, "请重新执行模型资产上传。", 404)
            provider = self._provider(str(artifact["project_id"]), str(artifact["storage_source_id"]))
            object_key = str(artifact["object_key"])
            filename = str(artifact.get("file_name") or "model.bin").replace('"', "")
        self._verify_download_object_identity(artifact, provider, object_key)
        url = provider.generate_preview_url(object_key, expires_seconds=600)
        if url:
            return RedirectResponse(url=url, status_code=302)
        stream = provider.open_reader(object_key)

        def chunks():
            try:
                while True:
                    block = stream.read(1024 * 1024)
                    if not block:
                        break
                    yield block
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        return StreamingResponse(
            chunks(),
            media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )



def artifact_delivery_quality_projection(
    data_dir: str | Path, artifact: Mapping[str, Any],
) -> Dict[str, Any]:
    """Read-only HTTP projection of one model artifact's delivery quality.

    Reuses ``delivery_artifact_quality_preflight`` (and therefore
    ``assert_delivery_quality_eligibility``). Archive/download/attachment
    delivery of a legal but unverified model stays visible, while formal
    activation and real hardware acceptance are only claimed with real evidence.
    """
    quality = delivery_artifact_quality_preflight(data_dir, artifact)
    return {
        "quality_preflight": quality,
        "formal_activation_eligible": bool(quality.get("formal_activation_eligible")),
        "delivery_presentation": str(quality.get("delivery_presentation") or "UNVERIFIED_ATTACHMENT"),
        "hardware_acceptance": str(quality.get("hardware_acceptance") or "NOT_VERIFIED"),
        "present_as_formal_activation": bool(quality.get("present_as_formal_activation")),
        "present_as_hardware_accepted": bool(quality.get("present_as_hardware_accepted")),
        "attachment_delivery_allowed": bool(quality.get("attachment_delivery_allowed")),
        "numeric_status_alone_is_sufficient": False,
        "code": str(quality.get("code") or ""),
        "reasons": list(quality.get("reasons") or []),
    }


class ExternalPublishRequest(BaseModel):
    request_id: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9_-]*$")


def external_algorithm_publish_router(
    *,
    data_dir: Path,
    get_project: Callable[[str], Any],
    project_dir: Callable[[str], Path],
    algorithms_file: Callable[[str], Path],
    external_secret_store_factory: Callable[[], Any],
    storage_sources_factory: Callable[[], StorageSourceRepository],
    storage_credentials_factory: Callable[[], SecretCredentialStore],
) -> APIRouter:
    router = APIRouter(tags=["external-algorithm-publish"])
    service = ExternalAlgorithmPublishService(
        data_dir=Path(data_dir), project_dir=project_dir, algorithms_file=algorithms_file,
        external_secret_store_factory=external_secret_store_factory,
        storage_sources_factory=storage_sources_factory,
        storage_credentials_factory=storage_credentials_factory,
    )
    worker_lock = FileLock(str(service.repository.root / ".auto-publish-worker.lock"), timeout=0)
    asset_worker_lock = FileLock(str(service.model_assets.repository.root / ".auto-upload-worker.lock"), timeout=0)

    def worker_loop() -> None:
        while True:
            try:
                try:
                    with asset_worker_lock.acquire(timeout=0):
                        service.model_assets.run_auto_upload_once()
                except Timeout:
                    pass
                if service.auto_publish_ready():
                    try:
                        with worker_lock.acquire(timeout=0):
                            service.run_auto_publish_once()
                    except Timeout:
                        pass
            except Exception:
                pass
            # One canonical owner remains responsible for publishing. A durable
            # training/conversion request wakes it immediately; 30 seconds is
            # retained only as the recovery scan interval.
            wait_for_external_publish_owner(30)

    threading.Thread(target=worker_loop, name="external-algorithm-auto-publish", daemon=True).start()

    @router.get("/api/v64/external-publish/config")
    def get_publish_config():
        return {"ok": True, **service.public_config()}

    @router.get("/api/v64/model-artifacts/config")
    def get_model_artifact_config():
        return {"ok": True, **service.model_assets.public_config()}

    @router.put("/api/v64/model-artifacts/config")
    def save_model_artifact_config(payload: ModelArtifactConfigPayload):
        return {"ok": True, "config": service.model_assets.save_config(payload)}

    @router.put("/api/v64/model-artifacts/oss-config")
    def save_model_artifact_oss_config(payload: ArtifactOSSConfigPayload):
        return {"ok": True, **service.model_assets.save_artifact_oss_config(payload)}

    @router.post("/api/v64/model-artifacts/storage-test")
    def test_model_artifact_storage(payload: StorageTestPayload):
        return service.model_assets.test_artifact_storage(
            payload.storage_source_id,
            payload.public_base_url,
        )

    @router.get("/api/v64/model-artifacts")
    def list_model_artifacts(
        project_id: str = Query(default=""), algorithm_id: str = Query(default=""),
        version_id: str = Query(default=""), status: str = Query(default=""),
        limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
    ):
        items = service.model_assets.repository.list(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
            status=status, limit=limit, offset=offset,
        )
        quality_rows = []
        for item in items:
            # Read-only projection; unregistered/unreadable rows degrade to an
            # explicit UNVERIFIED_ATTACHMENT instead of hiding archive/download.
            try:
                projection = artifact_delivery_quality_projection(service.data_dir, item)
            except Exception as error:  # noqa: BLE001 - listing never fails on quality
                projection = {
                    "quality_preflight": {
                        "schema": DELIVERY_QUALITY_SCHEMA,
                        "target": str(item.get("target") or ""),
                        "formal_activation_eligible": False,
                        "delivery_presentation": "UNVERIFIED_ATTACHMENT",
                        "hardware_acceptance": "NOT_VERIFIED",
                        "attachment_delivery_allowed": False,
                        "numeric_status_alone_is_sufficient": False,
                        "code": "ELIGIBILITY_CHECK_FAILED",
                        "reasons": [f"{type(error).__name__}: {error}"[:300]],
                    },
                    "formal_activation_eligible": False,
                    "delivery_presentation": "UNVERIFIED_ATTACHMENT",
                    "hardware_acceptance": "NOT_VERIFIED",
                    "present_as_formal_activation": False,
                    "present_as_hardware_accepted": False,
                    "attachment_delivery_allowed": False,
                    "numeric_status_alone_is_sufficient": False,
                    "code": "ELIGIBILITY_CHECK_FAILED",
                    "reasons": [f"{type(error).__name__}: {error}"[:300]],
                }
            item.update(projection)
            quality_rows.append(projection)
        return {
            "ok": True,
            "items": items,
            "summary": service.model_assets.repository.summary(project_id=project_id),
            "delivery_quality": {
                "schema": DELIVERY_QUALITY_SCHEMA,
                "formal_activation_eligible_count": sum(
                    1 for row in quality_rows if row["formal_activation_eligible"]
                ),
                "attachment_delivery_allowed_count": sum(
                    1 for row in quality_rows if row["attachment_delivery_allowed"]
                ),
                "hardware_accepted_count": sum(
                    1 for row in quality_rows
                    if row["hardware_acceptance"] == "VERIFIED"
                ),
                "numeric_status_alone_is_sufficient": False,
            },
        }

    @router.post("/api/v64/model-artifacts/{artifact_id}/retry")
    def retry_model_artifact(artifact_id: str):
        return {"ok": True, "artifact": service.model_assets.retry(artifact_id)}

    @router.post("/api/v64/model-artifacts/run-auto")
    def run_model_artifact_auto_upload():
        return {"ok": True, **service.model_assets.run_auto_upload_once()}

    @router.put("/api/v64/external-publish/config")
    def save_publish_config(payload: ExternalPublishConfigPayload):
        return {"ok": True, "config": _provider_browser_response(service.save_config(payload))}

    @router.get("/api/v64/external-publish/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}")
    def get_publication_status(project_id: str, algorithm_id: str, version_id: str):
        get_project(project_id)
        return service.publication_status(project_id, algorithm_id, version_id)

    @router.put("/api/v64/external-publish/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/selection")
    def select_weight_artifact(project_id: str, algorithm_id: str, version_id: str, payload: WeightArtifactSelection):
        get_project(project_id)
        return service.select_publication_artifact(project_id,algorithm_id,version_id,**payload.model_dump())

    @router.post("/api/v64/external-publish/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/remote-check")
    def remote_check_publication(project_id: str, algorithm_id: str, version_id: str):
        get_project(project_id)
        return service.remote_check(project_id, algorithm_id, version_id)

    @router.post("/api/v64/external-publish/projects/{project_id}/algorithms/{algorithm_id}/versions/{version_id}/publish")
    def publish_version(project_id: str, algorithm_id: str, version_id: str, payload: ExternalPublishRequest | None = None):
        get_project(project_id)
        return service.publish(
            project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
            automatic=False, request_id=payload.request_id if payload else "",
        )

    @router.get("/api/v64/model-artifacts/{artifact_id}/download")
    def download_artifact(artifact_id: str):
        return service.download(artifact_id)

    @router.post("/api/v64/external-publish/run-auto")
    def run_auto_publish():
        return {"ok": True, **service.run_auto_publish_once()}

    return router
