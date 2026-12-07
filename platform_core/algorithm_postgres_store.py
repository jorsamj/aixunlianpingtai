"""PostgreSQL implementation of the algorithm-domain repository contract (T8.1).

This is the only module (together with the SQLite store) allowed to contain
dialect-specific SQL.  It implements the same contract and the same public
error codes as :class:`AlgorithmSqlStore`; presentation-only projections are
declared unsupported and fail closed instead of silently reading SQLite.

The provider is never opened implicitly: the factory requires a cutover
admission record, and ``ensure_ready`` re-validates that admission against the
database before any read or write.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any, Mapping, Sequence

from .algorithm_postgres_schema import require_current_schema
from .algorithm_retirement_bridge import validate_retirement_replacement
from .algorithm_repository import (
    CLEANUP_OPERATIONS,
    CORE_OPERATIONS,
    HISTORY_EVIDENCE_OPERATIONS,
    PRESENTATION_OPERATIONS,
    PROVIDER_POSTGRESQL,
    AlgorithmAdmissionRequired,
    AlgorithmProviderUnsupported,
    AlgorithmRepositoryError,
)
from .algorithm_shadow import (
    CONTRACT_VERSION,
    CONTRACT_VERSION_V2,
    CONTRACT_VERSION_V3,
    SCHEMA_VERSION,
    SCHEMA_VERSION_V2,
    SCHEMA_VERSION_V3,
    _digest,
    _snapshot_body,
)
from .algorithm_sql_store import AlgorithmSqlStore, _business_change
from .errors import PlatformError

ALGORITHM_COLUMNS = (
    "id, project_id, name, remark, industry, algorithm_type, current_version_id, "
    "source_type, provider_type, external_product_id, external_product_code, "
    "external_category_id, external_analysis_id, external_active::int AS external_active, "
    "master_data_readonly::int AS master_data_readonly, external_last_synced_at, "
    "created_at, updated_at, sort_index, payload::text AS payload_json"
)
#: Snapshot/migration projection only. The per-algorithm revision (D4) is part of
#: the project's exported content, but it is deliberately not added to the
#: request/response read paths that use ``ALGORITHM_COLUMNS`` above.
SNAPSHOT_ALGORITHM_COLUMNS = ALGORITHM_COLUMNS + ", algorithm_revision"
VERSION_COLUMNS = (
    "id, algorithm_id, version_name, version_no, training_job_id, framework, "
    "training_status, stored_path, model_name, artifact_verified::int AS artifact_verified, "
    "trainable::int AS trainable, external_analysis_id, external_algo_version_id, "
    "external_publish_status, created_at, finished_at, sort_index, "
    "payload::text AS payload_json"
)
ANALYSIS_COLUMNS = (
    "algorithm_id, external_analysis_id, analysis_name, analysis_type, "
    "is_default::int AS is_default, active::int AS active, "
    "compute_platform_ids::text AS compute_platform_ids_json, sort_index, "
    "payload::text AS payload_json"
)
_LEGACY_REMOTE_VERSION_FIELDS = frozenset({
    "external_algo_version_id",
    "external_publish_status",
})
_PORTED_PRESENTATION = (
    "bootstrap_summary", "training_display_refs", "asset_algorithm_basic",
    "asset_versions", "asset_version", "asset_algorithms", "library_algorithms",
)
_UNSUPPORTED = tuple(
    name for name in PRESENTATION_OPERATIONS if name not in _PORTED_PRESENTATION
)
#: Declared capability gap of this provider (single source for the cutover tool).
UNSUPPORTED_OPERATIONS = _UNSUPPORTED


_VERSION_DISPLAY_KEYS = (
    "size_bytes", "size_mb", "sha256", "model_sha256", "format", "source_type",
    "status", "parent_version_id", "base_version_id", "artifact_id", "map50",
    "mAP50", "remark",
)
_LINEAGE_KEYS = (
    "base_version_id", "parent_version_id", "source_version_id", "task_id",
    "snapshot_id", "algorithm_id", "version_id", "iteration",
)
_METADATA_KEYS = (
    "image_width", "image_height", "framework_version", "class_count",
    "label_source", "label_validation_status", "yolo_version",
)


def _payload_json_sql(prefix: str, keys, column: str = "v.payload") -> str:
    """JSONB equivalent of ``model_asset_views.json_fields`` (same aliases).

    Only the small contract fields are extracted in SQL, so a page read never
    deserializes archived training evidence. The result is cast to text so the
    existing pure projections decode it exactly as they decode SQLite rows.
    """
    segments = [part for part in prefix.split(".") if part]
    parts: list[str] = []
    for key in keys:
        path = ",".join(segments + [key])
        parts.append("'" + key + "'")
        parts.append(column + "#>'{" + path + "}'")
    return "jsonb_build_object(" + ",".join(parts) + ")::text"


def _version_columns_sql(detail: bool = False) -> str:
    """PostgreSQL column list with the exact aliases ``version_record`` expects."""
    from .model_asset_views import METRICS, PARAMETERS

    parts = [
        "v.id,v.algorithm_id,v.version_name,v.version_no,v.training_job_id,v.framework,"
        "v.training_status,v.artifact_verified,v.trainable,v.external_publish_status,"
        "v.created_at,v.finished_at,v.stored_path,v.model_name"
        ",CASE WHEN length(btrim(coalesce(v.stored_path,'')))>0 THEN 1 ELSE 0 END AS has_model"
        ",CASE WHEN jsonb_typeof(v.payload->'training_lineage')='object' THEN 1 ELSE 0 END AS has_lineage"
        ",CASE WHEN jsonb_typeof(v.payload->'evaluation')='object' THEN 1 ELSE 0 END AS has_evaluation",
        _payload_json_sql("", _VERSION_DISPLAY_KEYS) + " AS display_json",
        _payload_json_sql("metrics.", METRICS) + " AS metrics_json",
        _payload_json_sql("evaluation.metrics.", METRICS) + " AS test_metrics_json",
    ]
    if detail:
        parts.append(_payload_json_sql("val_metrics.", METRICS) + " AS val_metrics_json")
        parts.append(
            _payload_json_sql("training_lineage.parameters.actual.", PARAMETERS)
            + " AS parameters_json"
        )
        parts.append(_payload_json_sql("training_lineage.", _LINEAGE_KEYS) + " AS lineage_json")
        parts.append(_payload_json_sql("model_metadata.", _METADATA_KEYS) + " AS metadata_json")
        parts.append(
            "(SELECT jsonb_agg(value) FROM ("
            "SELECT value FROM jsonb_array_elements_text("
            "coalesce(v.payload->'label_codes','[]'::jsonb)) LIMIT 256"
            "))::text AS classes_json"
        )
        parts.append(
            "jsonb_array_length(coalesce(v.payload->'label_codes','[]'::jsonb)) AS class_count"
        )
    return ",".join(parts)


class _Projection:
    """Reuse the SQLite store's pure row projections on PostgreSQL rows.

    PostgreSQL rows are selected as ``payload::text`` plus ``::int`` casts for
    boolean columns, so they have exactly the SQLite column shape.  Reusing the
    projections guarantees the same public object shape without duplicating it.
    """

    _json_object = staticmethod(AlgorithmSqlStore._json_object)
    _json_list = staticmethod(AlgorithmSqlStore._json_list)
    _overlay_optional = staticmethod(AlgorithmSqlStore._overlay_optional)
    _version_from_row = AlgorithmSqlStore._version_from_row
    _analysis_from_row = AlgorithmSqlStore._analysis_from_row
    _trainable_analysis_ids = staticmethod(AlgorithmSqlStore._trainable_analysis_ids)


_PROJECTION = _Projection()
_dumps = AlgorithmSqlStore._dumps
_nullable_text = AlgorithmSqlStore._nullable_text
_nullable_bool = AlgorithmSqlStore._nullable_bool
_json_object = AlgorithmSqlStore._json_object
_canonical_training_version = AlgorithmSqlStore._canonical_training_version
_analysis_is_active = AlgorithmSqlStore._analysis_is_active


def _psycopg():
    try:
        import psycopg
    except ImportError as error:  # pragma: no cover - depends on environment
        raise AlgorithmRepositoryError(
            "ALGORITHM_POSTGRES_DRIVER_MISSING",
            "psycopg 3 is required for the PostgreSQL algorithm provider",
        ) from error
    return psycopg


def _qualified_columns(columns: str, prefix: str) -> str:
    """Qualify bare column references for joined SELECTs, keeping aliases/casts."""
    parts: list[str] = []
    for part in columns.split(","):
        part = part.strip()
        name = part.split("::")[0].split(" AS ")[0].strip()
        parts.append(part.replace(name, f"{prefix}{name}", 1))
    return ", ".join(parts)


def _pg_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


class PostgresAlgorithmRepository:
    """Algorithm repository backed by the ``w5_algorithm`` PostgreSQL schema."""

    provider_name = PROVIDER_POSTGRESQL

    def __init__(self, dsn: str, project_id: str, *, admission: Mapping[str, Any] | None = None):
        self._dsn = str(dsn)
        self.project_id = str(project_id)
        self._admission = dict(admission) if admission else None
        self._ready = False

    # -- provider metadata -------------------------------------------------
    def capabilities(self) -> frozenset[str]:
        # The declared capability set must match what this class really serves:
        # core operations, the ported presentation projections, the bounded
        # history-reference evidence and the cleanup ledger served by schema V2.
        return (
            frozenset(CORE_OPERATIONS)
            | frozenset(_PORTED_PRESENTATION)
            | frozenset(HISTORY_EVIDENCE_OPERATIONS)
            | frozenset(CLEANUP_OPERATIONS)
        )

    def unsupported_operations(self) -> tuple[str, ...]:
        # Unsupported presentation projections remain explicit; the cutover still
        # independently refuses admission while cleanup receipts are unmigrated.
        return tuple(_UNSUPPORTED)

    # -- history-reference evidence ----------------------------------------
    # Equivalent contract to the SQLite reader: the authoritative revision, a
    # bounded existence probe and keyset-paged payload pages. Only the
    # non-structural `payload` JSONB is exposed, exactly like SQLite's
    # `payload_json`, so both backends match the same reference evidence.
    def history_revision(self) -> str | None:
        with self._read() as cursor:
            cursor.execute(
                "SELECT algorithm_revision FROM w5_algorithm.store_revision "
                "WHERE project_id=%s",
                (self.project_id,),
            )
            row = cursor.fetchone()
        return str(int(row["algorithm_revision"])) if row else None

    def history_has_versions(self) -> bool | None:
        with self._read() as cursor:
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s) AS present",
                (self.project_id,),
            )
            row = cursor.fetchone()
        return bool(row["present"]) if row else False

    def retirement_weight_cache_count(self, paths: Sequence[str], *, excluding: tuple[str, str] | None = None) -> int:
        """Count exact Weight path bindings from the admitted project catalog."""
        self._require_configured_admission()
        self.ensure_ready()
        with self._read_snapshot() as cursor:
            cursor.execute(
                """SELECT COUNT(*) AS total FROM w5_algorithm.algorithm_version v
                   CROSS JOIN LATERAL jsonb_array_elements(
                       CASE WHEN jsonb_typeof(v.payload->'external_weights')='array'
                            THEN v.payload->'external_weights' ELSE '[]'::jsonb END
                   ) AS w(weight)
                   WHERE v.project_id=%s AND NOT (v.algorithm_id=%s AND v.id=%s)
                     AND (w.weight->>'local_path')=ANY(%s)""",
                (self.project_id, *(excluding or ("", "")), list(paths)),
            )
            return int(cursor.fetchone()["total"])

    def history_algorithm_payloads(
        self, *, after: str | None = None, limit: int = 200
    ) -> list[tuple[str, dict]]:
        return self._history_payload_page("algorithm", after, limit)

    def history_version_payloads(
        self, *, after: str | None = None, limit: int = 200
    ) -> list[tuple[str, dict]]:
        return self._history_payload_page("algorithm_version", after, limit)

    def _history_payload_page(
        self, table: str, after: str | None, limit: int
    ) -> list[tuple[str, dict]]:
        if table not in ("algorithm", "algorithm_version"):
            raise AlgorithmRepositoryError(
                "ALGORITHM_HISTORY_TABLE_INVALID",
                "unsupported history payload table",
                detail=str(table),
            )
        page = int(limit)
        if not 1 <= page <= 500:
            raise AlgorithmRepositoryError(
                "ALGORITHM_HISTORY_PAGE_INVALID",
                "history payload page size must be 1..500",
                detail=str(limit),
            )
        statement = (
            f"SELECT id, payload::text AS payload_json FROM w5_algorithm.{table} "
            "WHERE project_id=%s"
        )
        parameters: list[Any] = [self.project_id]
        if after is not None:
            statement += " AND id > %s"
            parameters.append(str(after))
        statement += " ORDER BY id ASC LIMIT %s"
        parameters.append(page)
        with self._read() as cursor:
            cursor.execute(statement, parameters)
            rows = cursor.fetchall()
        return [
            (str(row["id"]), _json_object(row["payload_json"])) for row in rows
        ]

    # -- external algorithm cleanup -----------------------------------------
    # The ledger is part of schema V2 and shares one transaction with the
    # algorithm retirement flags and the revision bump. Repository CRUD,
    # idempotent updates and the snapshot roundtrip are covered by contract
    # tests; the cutover still independently requires CLEANUP_DOMAIN_MIGRATED
    # and no production switch is enabled by this declaration.
    cleanup_supported = True

    def cleanup_require_admission(self) -> None:
        self._require_configured_admission()

    def _require_configured_admission(self) -> None:
        """Cleanup is a write-authority domain: no admission, no connection."""
        if not self._admission:
            raise AlgorithmAdmissionRequired(
                "ALGORITHM_POSTGRES_ADMISSION_REQUIRED",
                "PostgreSQL repository requires a cutover admission record",
                detail=f"project={self.project_id!r}",
            )

    def _require_project(self, project_id: str) -> str:
        """Every project argument must match the project this repository bound."""
        if str(project_id) != str(self.project_id):
            raise AlgorithmRepositoryError(
                "ALGORITHM_CLEANUP_PROJECT_MISMATCH",
                "cleanup operation belongs to another project",
                detail=f"requested={project_id!r} bound={self.project_id!r}",
            )
        return str(self.project_id)

    _CLEANUP_COLUMNS = (
        "project_id, operation_id, algorithm_id, product_id, generation, state, "
        "payload, created_at, updated_at"
    )

    def _cleanup_row(self, row) -> dict | None:
        if row is None:
            return None
        payload = row.get("payload")
        if isinstance(payload, Mapping):
            return dict(payload)
        return json.loads(payload) if payload else None

    def cleanup_ensure_schema(self) -> None:
        self._require_configured_admission()
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT to_regclass(%s) AS present",
                ("w5_algorithm.external_algorithm_cleanup",),
            )
            present = cursor.fetchone()["present"]
        if present is None:
            raise AlgorithmRepositoryError(
                "ALGORITHM_PG_CLEANUP_SCHEMA_MISSING",
                "the cleanup ledger table is not installed",
                detail="run the explicit schema upgrade (schema-init --allow-upgrade)",
            )

    def cleanup_get(self, operation_id: str) -> dict | None:
        self._require_configured_admission()
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                f"SELECT {self._CLEANUP_COLUMNS} FROM "
                "w5_algorithm.external_algorithm_cleanup "
                "WHERE project_id=%s AND operation_id=%s",
                (self.project_id, str(operation_id)),
            )
            return self._cleanup_row(cursor.fetchone())

    def cleanup_list(self) -> list[dict]:
        self._require_configured_admission()
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                f"SELECT {self._CLEANUP_COLUMNS} FROM "
                "w5_algorithm.external_algorithm_cleanup WHERE project_id=%s "
                "ORDER BY created_at, operation_id",
                (self.project_id,),
            )
            return [
                value for value in (self._cleanup_row(row) for row in cursor.fetchall())
                if value is not None
            ]

    def cleanup_summary(self, *, project_id: str, suspected_state: str) -> dict[str, int]:
        project_id = self._require_project(project_id)
        self._require_configured_admission()
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT state,count(*) AS total FROM "
                "w5_algorithm.external_algorithm_cleanup WHERE project_id=%s "
                "GROUP BY state",
                (str(project_id),),
            )
            counts = {str(row["state"]): int(row["total"]) for row in cursor.fetchall()}
            cursor.execute(
                "SELECT count(*) AS total FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND payload->>'external_deletion_status'=%s",
                (str(project_id), str(suspected_state)),
            )
            counts[str(suspected_state)] = int(cursor.fetchone()["total"])
        return counts

    def cleanup_public_operations(
        self, *, project_id: str, suspected_state: str, limit: int, offset: int
    ) -> list[dict]:
        project_id = self._require_project(project_id)
        self._require_configured_admission()
        self.ensure_ready()
        with self._read_snapshot() as cursor:
            cursor.execute(
                """
                SELECT operation_id,updated_at,'operation' AS kind,payload,payload,
                       '' AS id,'' AS name,'' AS external_product_id
                FROM w5_algorithm.external_algorithm_cleanup WHERE project_id=%s
                UNION ALL
                SELECT 'suspect:'||id,
                       CASE WHEN COALESCE(
                                NULLIF(payload->>'external_deletion_checked_at',''),
                                NULLIF(payload->>'external_deletion_since','')
                            ) IS NOT NULL
                            AND pg_input_is_valid(COALESCE(
                                NULLIF(payload->>'external_deletion_checked_at',''),
                                NULLIF(payload->>'external_deletion_since','')
                            ), 'timestamptz')
                            THEN COALESCE(
                                NULLIF(payload->>'external_deletion_checked_at',''),
                                NULLIF(payload->>'external_deletion_since','')
                            )::timestamptz END,
                       'suspect',payload,payload,id,name,external_product_id
                FROM w5_algorithm.algorithm
                WHERE project_id=%s AND payload->>'external_deletion_status'=%s
                ORDER BY updated_at DESC NULLS LAST,operation_id DESC
                LIMIT %s OFFSET %s
                """,
                (str(project_id), str(project_id), str(suspected_state),
                 int(limit), int(offset)),
            )
            rows = cursor.fetchall()
        result = []
        for row in rows:
            if str(row["kind"]) == "suspect":
                result.append({"kind": "suspect", "row": {
                    "id": row["id"], "name": row["name"],
                    "external_product_id": row["external_product_id"],
                    "payload_json": json.dumps(row["payload"], ensure_ascii=False),
                }})
            else:
                result.append({"kind": "operation", "operation": self._cleanup_row(row)})
        return result

    def cleanup_public_operation(
        self, *, project_id: str, operation_id: str, suspected_state: str
    ) -> dict | None:
        project_id = self._require_project(project_id)
        if not str(operation_id).startswith("suspect:"):
            return self.cleanup_get(operation_id)
        self._require_configured_admission()
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT id,name,external_product_id,payload FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s AND "
                "payload->>'external_deletion_status'=%s",
                (str(project_id), str(operation_id)[len("suspect:"):],
                 str(suspected_state)),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return {"kind": "suspect", "row": {
            "id": row["id"], "name": row["name"],
            "external_product_id": row["external_product_id"],
            "payload_json": json.dumps(row["payload"], ensure_ascii=False),
        }}

    def cleanup_confirm_deleted(
        self,
        *,
        operation_id: str,
        algorithm_id: str,
        product_id: str,
        provider: str,
        completed_state: str,
        algorithm_patch: Mapping[str, Any],
        operation: Mapping[str, Any],
        now: str,
    ) -> dict[str, Any]:
        """Persist the confirmed intent and the algorithm retirement atomically."""
        self._require_configured_admission()
        with self._write() as cursor:
            cursor.execute(
                "SELECT payload FROM w5_algorithm.external_algorithm_cleanup "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            old = self._cleanup_row(cursor.fetchone())
            if old is not None:
                return {"outcome": "existing", "operation": old}
            row = self._read_one(cursor, str(algorithm_id))
            if (
                not row
                or row.get("source_type") != "EXTERNAL"
                or row.get("provider_type") != str(provider)
                or str(row.get("external_product_id")) != str(product_id)
            ):
                return {"outcome": "identity_changed", "operation": None}
            cursor.execute(
                "SELECT payload FROM w5_algorithm.external_algorithm_cleanup "
                "WHERE project_id=%s AND algorithm_id=%s AND product_id=%s "
                "AND state<>%s FOR UPDATE",
                (self.project_id, str(algorithm_id), str(product_id),
                 str(completed_state)),
            )
            active = self._cleanup_row(cursor.fetchone())
            if active is not None:
                if row.get("external_cleanup_operation_id") != active["operation_id"]:
                    return {"outcome": "generation_changed", "operation": None}
                return {"outcome": "existing", "operation": active}
            row.update(dict(algorithm_patch))
            row["external_cleanup_operation_id"] = str(operation_id)
            self._update_algorithm(cursor, row)
            self._bump_revision(cursor)
            record = dict(operation)
            record["name"] = str(row.get("name") or algorithm_id)
            cursor.execute(
                "INSERT INTO w5_algorithm.external_algorithm_cleanup ("
                + self._CLEANUP_COLUMNS + ") VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,"
                "%s::timestamptz,%s::timestamptz)",
                (
                    self.project_id, str(operation_id), str(algorithm_id),
                    str(product_id), str(record.get("generation") or operation_id),
                    str(record["state"]),
                    json.dumps(record, ensure_ascii=False),
                    str(now), str(now),
                ),
            )
        return {"outcome": "created", "operation": record}

    def cleanup_update(
        self,
        *,
        project_id: str,
        operation_id: str,
        patch: Mapping[str, Any],
        remove_algorithm: bool,
        expected_states: Sequence[str] | None,
        completed_state: str,
        now: str,
    ) -> dict[str, Any]:
        """Advance one receipt, keeping the algorithm status in the same txn."""
        project_id = self._require_project(project_id)
        # Identity fields are immutable: a patch may advance state, never rewrite
        # who this operation is. task_id and evidence stay part of the payload by
        # the existing Outbox contract.
        immutable = {
            "project_id", "operation_id", "algorithm_id", "product_id",
            "generation", "created_at",
        }
        rewritten = immutable.intersection(patch)
        if rewritten:
            raise AlgorithmRepositoryError(
                "ALGORITHM_CLEANUP_IDENTITY_IMMUTABLE",
                "cleanup identity fields cannot be rewritten",
                detail=f"fields={sorted(rewritten)}",
            )
        self._require_configured_admission()
        with self._write() as cursor:
            cursor.execute(
                "SELECT " + self._CLEANUP_COLUMNS + " FROM "
                "w5_algorithm.external_algorithm_cleanup "
                "WHERE project_id=%s AND operation_id=%s FOR UPDATE",
                (self.project_id, str(operation_id)),
            )
            op = self._cleanup_row(cursor.fetchone())
            if op is None:
                return {"outcome": "missing", "operation": None}
            row = self._read_one(cursor, str(op["algorithm_id"]))
            if op["state"] == str(completed_state):
                return {"outcome": "completed", "operation": op}
            if expected_states is not None and op["state"] not in expected_states:
                return {"outcome": "state_changed", "operation": op}
            if (
                not row
                or row.get("external_cleanup_operation_id") != str(operation_id)
                or not row.get("external_delete_pending")
                or str(row.get("external_product_id")) != op["product_id"]
            ):
                return {"outcome": "generation_changed", "operation": op}
            if any(patch.get(key, op.get(key)) != op.get(key) for key in ("state", "phase")):
                op.setdefault("history", []).append({
                    "state": patch.get("state", op["state"]),
                    "phase": patch.get("phase", op["phase"]),
                    "observed_at": str(now),
                })
            changed = any(
                key not in ("updated_at", "history")
                and patch.get(key) != op.get(key)
                for key in patch
            )
            if not changed and not remove_algorithm:
                return {"outcome": "updated", "operation": op}
            op.update(dict(patch), updated_at=str(now))
            algorithm_changed = False
            if remove_algorithm:
                if op["state"] != str(completed_state):
                    return {"outcome": "not_complete", "operation": op}
                cursor.execute(
                    "DELETE FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                    (str(project_id), str(op["algorithm_id"])),
                )
                algorithm_changed = True
            elif row:
                if row.get("external_deletion_status") != op["state"]:
                    row.update(external_deletion_status=op["state"])
                    self._update_algorithm(cursor, row)
                    algorithm_changed = True
            cursor.execute(
                "UPDATE w5_algorithm.external_algorithm_cleanup SET state=%s,"
                "payload=%s::jsonb,updated_at=%s::timestamptz "
                "WHERE project_id=%s AND operation_id=%s",
                (
                    op["state"], json.dumps(op, ensure_ascii=False),
                    op["updated_at"], self.project_id, str(operation_id),
                ),
            )
            # A ledger change is migrated content: it must move the revision, or a
            # later V2 snapshot would differ at the same revision.
            if algorithm_changed or changed:
                self._bump_revision(cursor)
        return {"outcome": "updated", "operation": op}

    def __repr__(self) -> str:  # never render the DSN
        return f"PostgresAlgorithmRepository(project_id={self.project_id!r})"

    # -- connection plumbing ----------------------------------------------
    def _connect(self):
        psycopg = _psycopg()
        from psycopg.rows import dict_row

        return psycopg.connect(self._dsn, row_factory=dict_row)

    @contextmanager
    def _read(self):
        connection = self._connect()
        try:
            with connection.cursor() as cursor:
                yield cursor
        finally:
            connection.close()

    @contextmanager
    def _read_snapshot(self):
        """One consistent read-only snapshot across several statements.

        Multi-statement projections (list + total + filter options + revision)
        must not observe different commits, otherwise a page can disagree with
        its own total. REPEATABLE READ READ ONLY gives exactly that without
        touching the write-transaction contract.
        """
        psycopg = _psycopg()
        connection = self._connect()
        try:
            connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            connection.read_only = True
            with connection.cursor() as cursor:
                yield cursor
            connection.rollback()
        finally:
            connection.close()

    @contextmanager
    def _write(self):
        connection = self._connect()
        try:
            with connection.cursor() as cursor:
                # The ownership verdict and the write must be one transaction:
                # a separate ``ensure_ready`` connection let a cutover or
                # rollback commit a different authority between the check and
                # the write (TOCTOU). Locking the cutover row FOR UPDATE makes
                # the switch wait for this write, and this write wait for an
                # in-flight switch.
                self._require_write_authority(cursor)
                yield cursor
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    #: Transition phases during which neither provider may accept writes.
    _WRITABLE_PHASES = frozenset({"steady", "switched", "POSTGRES_ACTIVE"})

    def _require_write_authority(self, cursor) -> None:
        """Verify admission and writer generation inside the write transaction."""
        record = self._admission
        if not record:
            raise AlgorithmAdmissionRequired(
                "ALGORITHM_POSTGRES_WRITE_ADMISSION_REQUIRED",
                "PostgreSQL writes require an explicit cutover admission",
                detail="this provider instance has no admission record",
            )
        cursor.execute(
            "SELECT authoritative_provider,admission_id,writer_generation,revoked_at,evidence "
            "FROM w5_algorithm.cutover_state WHERE project_id=%s FOR UPDATE",
            (self.project_id,),
        )
        row = cursor.fetchone()
        stale_reason = ""
        if row is None:
            stale_reason = "no cutover state for this project"
        elif str(row["authoritative_provider"]) != PROVIDER_POSTGRESQL:
            stale_reason = f"authoritative provider is {row['authoritative_provider']}"
        elif str(row["admission_id"]) != str(record.get("admission_id") or ""):
            stale_reason = "admission id does not match the database"
        elif int(row["writer_generation"]) != int(record.get("writer_generation") or 0):
            stale_reason = "writer generation advanced; re-admit before using PostgreSQL"
        elif row["revoked_at"] is not None:
            stale_reason = "admission was revoked"
        else:
            evidence = row.get("evidence") if isinstance(row, Mapping) else None
            phase = ""
            maintenance: Mapping[str, Any] = {}
            if isinstance(evidence, Mapping):
                phase = str(evidence.get("phase") or "").strip()
                raw_maintenance = evidence.get("maintenance")
                if isinstance(raw_maintenance, Mapping):
                    maintenance = raw_maintenance
            if phase and phase not in self._WRITABLE_PHASES:
                stale_reason = f"cutover transition is in phase {phase!r}"
            elif not phase and str(record.get("admission_mode") or "") == "maintenance":
                # A maintenance admission always carries its settled phase; an
                # empty one means the hand-off never completed, so writes are
                # not provably owned. Legacy admissions predate that contract.
                stale_reason = "maintenance admission has no persisted phase"
            elif str(record.get("operation_id") or "") and maintenance and (
                str(maintenance.get("operation_id") or "")
                != str(record.get("operation_id") or "")
            ):
                stale_reason = (
                    "persisted maintenance operation "
                    f"{maintenance.get('operation_id')!r} is not this admission's "
                    f"{record.get('operation_id')!r}"
                )
        if stale_reason:
            raise AlgorithmAdmissionRequired(
                "ALGORITHM_POSTGRES_ADMISSION_STALE",
                "PostgreSQL admission is no longer valid",
                detail=stale_reason,
            )

    # -- schema and admission ---------------------------------------------
    def ensure_ready(self) -> None:
        connection = self._connect()
        try:
            require_current_schema(connection)
            self._require_admission(connection)
        finally:
            connection.close()
        self._ready = True

    def _require_admission(self, connection) -> None:
        record = self._admission
        if not record:
            return
        from psycopg.rows import dict_row

        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT authoritative_provider,admission_id,writer_generation,revoked_at "
                "FROM w5_algorithm.cutover_state WHERE project_id=%s",
                (self.project_id,),
            )
            row = cursor.fetchone()
        stale_reason = ""
        if row is None:
            stale_reason = "no cutover state for this project"
        elif str(row["authoritative_provider"]) != PROVIDER_POSTGRESQL:
            stale_reason = f"authoritative provider is {row['authoritative_provider']}"
        elif str(row["admission_id"]) != str(record.get("admission_id") or ""):
            stale_reason = "admission id does not match the database"
        elif int(row["writer_generation"]) != int(record.get("writer_generation") or 0):
            stale_reason = "writer generation advanced; re-admit before using PostgreSQL"
        elif row["revoked_at"] is not None:
            stale_reason = "admission was revoked"
        if stale_reason:
            raise AlgorithmAdmissionRequired(
                "ALGORITHM_POSTGRES_ADMISSION_STALE",
                "PostgreSQL admission is no longer valid",
                detail=stale_reason,
            )

    def _check_operation(self, name: str) -> None:
        if name in _UNSUPPORTED:
            raise AlgorithmProviderUnsupported(
                "ALGORITHM_PROVIDER_OPERATION_UNSUPPORTED",
                f"operation {name} is not implemented by the PostgreSQL provider",
                detail=(
                    "presentation projections remain served by the SQLite provider until "
                    "they are ported; no silent fallback is performed"
                ),
            )

    # -- meta --------------------------------------------------------------
    def bootstrap_summary(self, limit: int = 500):
        """Bounded boot rows from PostgreSQL, never version/report hydration."""
        bound = max(1, min(500, int(limit)))
        with self._read_snapshot() as cursor:
            cursor.execute(
                "SELECT count(*) AS total FROM w5_algorithm.algorithm WHERE project_id=%s",
                (self.project_id,),
            )
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                "SELECT id,name,remark,industry,algorithm_type,current_version_id,"
                "created_at,updated_at,source_type,master_data_readonly "
                "FROM w5_algorithm.algorithm WHERE project_id=%s "
                "ORDER BY sort_index, created_at DESC, id LIMIT %s",
                (self.project_id, bound),
            )
            rows = cursor.fetchall()
            revision = self._revision(cursor)
        return [dict(row, versions=[], versions_deferred=True) for row in rows], total, revision

    def training_display_refs(self, task_ids) -> dict[str, dict[str, Any]]:
        """Bounded task -> version reference index; no version payload hydration."""
        from .model_asset_views import text

        ids = list(dict.fromkeys(str(value) for value in task_ids))
        if not ids:
            return {}
        if len(ids) > 100:
            raise ValueError("task reference page too large")
        placeholders = ",".join(["%s"] * len(ids))
        with self._read() as cursor:
            cursor.execute(
                "SELECT v.training_job_id AS task_id, count(*) AS reference_count, "
                "min(a.id) AS algorithm_id, min(a.name) AS algorithm_name, "
                "min(v.id) AS version_id "
                "FROM w5_algorithm.algorithm_version v "
                "JOIN w5_algorithm.algorithm a "
                "ON a.project_id = v.project_id AND a.id = v.algorithm_id "
                f"WHERE v.project_id=%s AND v.training_job_id IN ({placeholders}) "
                "GROUP BY v.training_job_id",
                (self.project_id, *ids),
            )
            rows = cursor.fetchall()
        # Same contract as the SQLite projection: text() keeps numbers as
        # numbers and only sanitizes strings, so reference_count stays an int.
        return {
            row["task_id"]: {
                key: text(row[key])
                for key in (
                    "task_id", "reference_count", "algorithm_id",
                    "algorithm_name", "version_id",
                )
            }
            for row in rows
        }

    def asset_algorithm_basic(self, algorithm_id):
        """Single-algorithm editor projection (same contract as SQLite)."""
        from .model_asset_views import text

        with self._read() as cursor:
            cursor.execute(
                "SELECT id,name,remark,industry,algorithm_type,source_type,current_version_id,"
                "created_at,updated_at,provider_type,external_product_id,external_product_code,"
                "external_category_id,external_analysis_id,external_active,external_last_synced_at,"
                "payload->>'external_master_data_digest' AS external_master_data_digest,"
                "payload->>'master_data_readonly' AS master_data_readonly "
                "FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, str(algorithm_id)),
            )
            row = cursor.fetchone()
        if row is None:
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", "", status_code=404)
        result = {key: text(value) for key, value in dict(row).items()}
        clipped = []
        for key in ("name", "remark", "industry", "algorithm_type"):
            value = str(row[key] or "")
            result[key] = value[:16384]
            if len(value) > 16384:
                clipped.append(key)
        master_readonly = str(row["master_data_readonly"] or "").strip().lower() in {
            "1", "true", "t", "yes",
        }
        result["editable"] = not (
            str(row["source_type"] or "").upper() == "EXTERNAL" and master_readonly
        )
        result["deferred_fields"] = clipped
        if clipped:
            result["editable"] = False
        return result

    def asset_versions(self, algorithm_id, *, page=1, page_size=20):
        """One algorithm's version page; project and algorithm identity agree."""
        from .model_asset_views import text, version_record

        self._asset_page(page, page_size)
        with self._read_snapshot() as cursor:
            cursor.execute(
                "SELECT id,name,current_version_id,algorithm_type,source_type,provider_type "
                "FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, str(algorithm_id)),
            )
            row = cursor.fetchone()
            if row is None:
                raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", "", status_code=404)
            cursor.execute(
                "SELECT count(*) AS total FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s",
                (self.project_id, str(algorithm_id)),
            )
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                "SELECT " + _version_columns_sql() + " FROM w5_algorithm.algorithm_version v "
                "JOIN w5_algorithm.algorithm a "
                "ON a.project_id = v.project_id AND a.id = v.algorithm_id "
                "WHERE v.project_id=%s AND v.algorithm_id=%s "
                "ORDER BY v.created_at DESC, v.sort_index, v.id LIMIT %s OFFSET %s",
                (
                    self.project_id, str(algorithm_id),
                    page_size, (page - 1) * page_size,
                ),
            )
            rows = cursor.fetchall()
            cursor.execute(
                "SELECT id, version_name FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s "
                "ORDER BY created_at DESC, sort_index, id LIMIT 1",
                (self.project_id, str(algorithm_id)),
            )
            latest = cursor.fetchone()
            revision = self._revision(cursor)
        return {
            "project_id": self.project_id,
            "algorithm": {key: text(value) for key, value in dict(row).items()},
            "items": [version_record(item, _json_object) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "algorithm_revision": revision,
            "versions_deferred": False,
            "latest_created_version": (
                {"id": text(latest["id"]), "version_name": text(latest["version_name"])}
                if latest is not None else None
            ),
        }

    def asset_version(self, algorithm_id, version_id, *, detail=True):
        """One version inside one algorithm inside this project (no cross-links)."""
        from .model_asset_views import version_record

        with self._read() as cursor:
            cursor.execute(
                "SELECT " + _version_columns_sql(detail) + " FROM w5_algorithm.algorithm_version v "
                "JOIN w5_algorithm.algorithm a "
                "ON a.project_id = v.project_id AND a.id = v.algorithm_id "
                "WHERE a.project_id=%s AND a.id=%s AND v.id=%s",
                (self.project_id, str(algorithm_id), str(version_id)),
            )
            row = cursor.fetchone()
        if row is None:
            raise PlatformError(
                "ALGORITHM_VERSION_NOT_FOUND",
                "算法版本不存在或不属于当前算法",
                "",
                status_code=404,
            )
        return version_record(row, _json_object)

    def asset_algorithms(
        self, *, page=1, page_size=20, query="", algorithm_type="", industry="",
        source_type="", status="", sort="updated",
    ):
        """Filtered/sorted/paged algorithm list with filter options and revision."""
        from .model_asset_views import text

        self._asset_page(page, page_size)
        sorts = {
            "updated": "a.updated_at DESC,a.id",
            "created": "a.created_at DESC,a.id",
            "name": "a.name,a.id",
            "name_desc": "a.name DESC,a.id",
        }
        if sort not in sorts:
            raise PlatformError("ASSET_INVALID_QUERY", "排序参数非法", "", status_code=422)
        condition = ["a.project_id=%s"]
        args: list[Any] = [self.project_id]
        if query.strip():
            condition.append("position(lower(%s) in lower(a.name))>0")
            args.append(query.strip()[:120])
        expressions = {
            "algorithm_type": "a.algorithm_type",
            "industry": "a.industry",
            "source_type": "a.source_type",
            "status": "a.payload->>'status'",
        }
        for key, value in (
            ("algorithm_type", algorithm_type), ("industry", industry),
            ("source_type", source_type), ("status", status),
        ):
            if value:
                condition.append(expressions[key] + "=%s")
                args.append(value)
        where = " AND ".join(condition)
        with self._read_snapshot() as cursor:
            cursor.execute(
                "SELECT count(*) AS total FROM w5_algorithm.algorithm a WHERE " + where, args,
            )
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                "SELECT a.id,a.name,a.algorithm_type,a.industry,a.source_type,"
                "a.current_version_id,a.created_at,a.updated_at,"
                "a.payload->>'status' AS status,"
                "(SELECT count(*) FROM w5_algorithm.algorithm_version v "
                " WHERE v.project_id=a.project_id AND v.algorithm_id=a.id) AS version_count,"
                "(SELECT version_name FROM w5_algorithm.algorithm_version v "
                " WHERE v.project_id=a.project_id AND v.algorithm_id=a.id "
                " AND v.id=a.current_version_id) AS current_version_name "
                "FROM w5_algorithm.algorithm a WHERE " + where
                + " ORDER BY " + sorts[sort] + " LIMIT %s OFFSET %s",
                args + [page_size, (page - 1) * page_size],
            )
            rows = cursor.fetchall()
            options: dict[str, list] = {}
            for key, expression in expressions.items():
                cursor.execute(
                    "SELECT DISTINCT " + expression + " AS value FROM w5_algorithm.algorithm a "
                    "WHERE a.project_id=%s AND " + expression + " IS NOT NULL AND "
                    + expression + "<>'' ORDER BY 1 LIMIT 100",
                    (self.project_id,),
                )
                options[key] = [text(item["value"]) for item in cursor.fetchall()]
            revision = self._revision(cursor)
        items = []
        for row in rows:
            current_version_id = row["current_version_id"]
            items.append({
                **{key: text(value) for key, value in dict(row).items()},
                "versions_deferred": True,
                "current_version": (
                    {"id": current_version_id,
                     "version_name": text(row["current_version_name"])}
                    if current_version_id else None
                ),
            })
        return {
            "project_id": self.project_id,
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "algorithm_revision": revision,
            "filter_options": options,
        }

    def library_algorithms(
        self, *, statistics, master_digest="", categories=(), page=1, page_size=10,
        query="", algorithm_type="", industry="", source_type="",
        training_state="", category_ids="", sort="comprehensive",
    ):
        """Algorithm-library cards with the SQLite sort/filter/统计 semantics.

        Everything that decides the page (filters, trainability, mAP50 metric,
        ordering, LIMIT/OFFSET) runs in PostgreSQL; only the already-bounded
        page rows are post-processed, exactly like the SQLite owner does.
        """
        import json as _json

        self._asset_page(page, page_size)
        sorts = {
            "comprehensive": "(training_status IS NOT NULL) DESC,sort_index,created_at DESC,id",
            "updated": "COALESCE(NULLIF(updated_at,''),created_at) DESC NULLS LAST,sort_index,id",
            "training": "successful_training_count DESC,sort_index,id",
            "metric": "map50_percent DESC NULLS LAST,sort_index,id",
            "created": "created_at DESC NULLS LAST,id",
            "name": "name ASC NULLS FIRST,id",
            "name_desc": "name DESC NULLS LAST,id",
        }
        if (
            sort not in sorts
            or training_state not in ("", "all", "trainable", "training", "trained", "untrained", "blocked")
            or source_type not in ("", "all", "internal", "external")
        ):
            raise PlatformError("ASSET_INVALID_QUERY", "算法库查询参数非法", "", status_code=422)

        external = "upper(COALESCE(a.source_type,''))='EXTERNAL'"
        ready = (
            "CASE WHEN NOT (" + external + ") THEN (a.algorithm_type IN "
            "('yolo_ultralytics','paddle_detection')) "
            "WHEN upper(COALESCE(a.provider_type,''))<>'CHANG_LIAN' THEN TRUE "
            "WHEN a.external_active = FALSE THEN FALSE "
            "WHEN NOT EXISTS (SELECT 1 FROM w5_algorithm.algorithm_external_analysis x "
            "WHERE x.project_id=a.project_id AND x.algorithm_id=a.id "
            "AND x.analysis_type='1' AND (x.payload->>'status')='1') THEN FALSE "
            "WHEN %s='' OR COALESCE(a.payload->>'external_master_data_digest','')<>%s THEN FALSE "
            "ELSE TRUE END"
        )
        # mAP50: the first *numeric* candidate in priority order. JSONB typeof
        # keeps NULL, strings, booleans, objects and arrays out, so one broken
        # historical record can never fail the whole library query.
        metric_candidates = (
            "(VALUES (1, v.payload->'map50'), (2, v.payload->'mAP50'),"
            "(3, v.payload->'metrics'->'map50'), (4, v.payload->'metrics'->'mAP50'),"
            "(5, v.payload->'metrics'->'metrics/mAP50(B)'),"
            "(6, v.payload->'evaluation'->'metrics'->'map50'),"
            "(7, v.payload->'evaluation'->'metrics'->'mAP50'),"
            "(8, v.payload->'evaluation'->'metrics'->'metrics/mAP50(B)'))"
        )
        cards = (
            "WITH stats AS (SELECT * FROM jsonb_to_recordset(%s::jsonb) AS s("
            'algorithm_id text, "count" integer, active text, filter_active integer)),'
            "cards AS (SELECT a.id,a.name,a.remark,a.industry,a.algorithm_type,a.source_type,"
            "a.provider_type,a.external_category_id,a.external_product_id,a.external_active,"
            "a.current_version_id,a.created_at,a.updated_at,a.sort_index,"
            "a.payload->>'source_name' AS source_name,"
            "a.payload->>'external_deletion_status' AS external_status,"
            + ready +
            " AS trainable,COALESCE(stats.\"count\",0) AS successful_training_count,"
            "stats.active AS training_status,COALESCE(stats.filter_active,0) AS filter_active,"
            "(SELECT count(*) FROM w5_algorithm.algorithm_version n "
            "WHERE n.project_id=a.project_id AND n.algorithm_id=a.id) AS version_count,"
            "v.id AS current_record_id,v.version_name AS current_version_name,"
            "(SELECT lv.id FROM w5_algorithm.algorithm_version lv WHERE lv.project_id=a.project_id AND lv.algorithm_id=a.id "
            "ORDER BY lv.created_at DESC, lv.sort_index, lv.id LIMIT 1) AS latest_created_version_id,"
            "(SELECT lv.version_name FROM w5_algorithm.algorithm_version lv WHERE lv.project_id=a.project_id AND lv.algorithm_id=a.id "
            "ORDER BY lv.created_at DESC, lv.sort_index, lv.id LIMIT 1) AS latest_created_version_name,"
            "m.map50_percent "
            "FROM w5_algorithm.algorithm a "
            "LEFT JOIN w5_algorithm.algorithm_version v ON v.project_id=a.project_id "
            "AND v.algorithm_id=a.id AND v.id=a.current_version_id "
            "LEFT JOIN stats ON stats.algorithm_id=a.id "
            # The candidate is parsed inside a CASE, never by relying on WHERE
            # evaluation order: PostgreSQL may reorder conditions, so a cast in a
            # sibling predicate is not a safety guarantee. Strings, booleans,
            # objects and arrays yield NULL; non-finite spellings are rejected;
            # a value whose *scaled* magnitude cannot be represented as double
            # precision (upper or lower bound) yields NULL as well, so the next
            # priority candidate wins instead of the whole page failing.
            "LEFT JOIN LATERAL (SELECT CASE WHEN c.value>1 THEN c.value "
            "ELSE c.value*100 END"
            "::double precision AS map50_percent FROM ("
            "SELECT candidate_value.value FROM " + metric_candidates + " AS raw(ord,candidate) "
            "CROSS JOIN LATERAL (SELECT CASE "
            "WHEN jsonb_typeof(raw.candidate) IN ('number','string') "
            "AND lower(btrim(raw.candidate #>> '{}')) NOT IN "
            "('nan','-nan','infinity','-infinity','inf','-inf') "
            "AND pg_input_is_valid(btrim(raw.candidate #>> '{}'), 'numeric') "
            "THEN btrim(raw.candidate #>> '{}')::numeric END AS value"
            ") AS candidate_value "
            "WHERE candidate_value.value IS NOT NULL "
            "AND (candidate_value.value = 0 OR (abs(candidate_value.value) * "
            "(CASE WHEN candidate_value.value>1 THEN 1 ELSE 100 END)) "
            "BETWEEN 1e-300 AND 1e308) "
            "ORDER BY raw.ord LIMIT 1) c) m ON TRUE "
            "WHERE a.project_id=%s)"
        )
        args: list[Any] = [
            _json.dumps(statistics, ensure_ascii=False), str(master_digest),
            str(master_digest), self.project_id,
        ]
        conditions = ["1=1"]
        if query.strip():
            conditions.append(
                "(position(lower(%s) in lower(name))>0 OR position(lower(%s) in lower(id))>0)"
            )
            args.extend([query.strip(), query.strip()])
        for field, value in (("algorithm_type", algorithm_type), ("industry", industry)):
            if value:
                conditions.append(field + "=%s")
                args.append(value)
        if source_type in ("internal", "external"):
            operator = "=" if source_type == "external" else "<>"
            conditions.append("upper(COALESCE(source_type,''))" + operator + "'EXTERNAL'")
        selected = [value for value in category_ids.split(",") if value]
        if len(selected) > 100:
            raise PlatformError("ASSET_INVALID_QUERY", "品目选择超限", "", status_code=422)
        if selected:
            parents = {
                str(item.get("id", item.get("categoryId", ""))): str(item.get("parentId") or "")
                for item in categories
            }
            matched = set(selected)
            for category in parents:
                ancestor = category
                seen: set[str] = set()
                while ancestor and ancestor not in seen:
                    if ancestor in selected:
                        matched.add(category)
                        break
                    seen.add(ancestor)
                    ancestor = parents.get(ancestor, "")
            conditions.append("external_category_id = ANY(%s)")
            args.append(sorted(matched))
        conditions.extend({
            "trainable": ["trainable IS TRUE"],
            "blocked": ["trainable IS FALSE"],
            "training": ["filter_active=1"],
            "trained": ["version_count>0"],
            "untrained": ["version_count=0"],
        }.get(training_state, []))
        where = " WHERE " + " AND ".join(conditions)
        with self._read_snapshot() as cursor:
            cursor.execute(cards + "SELECT count(*) AS total FROM cards" + where, args)
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                cards + "SELECT * FROM cards" + where
                + " ORDER BY " + sorts[sort] + " LIMIT %s OFFSET %s",
                args + [page_size, (page - 1) * page_size],
            )
            rows = cursor.fetchall()
            options: dict[str, list] = {}
            for key in ("industry", "algorithm_type"):
                cursor.execute(
                    "SELECT DISTINCT " + key + " AS value FROM w5_algorithm.algorithm "
                    "WHERE project_id=%s AND " + key + "<>'' ORDER BY 1",
                    (self.project_id,),
                )
                options[key] = [item["value"] for item in cursor.fetchall()]
            revision = self._revision(cursor)
        items = []
        for row in rows:
            item = dict(row)
            item.pop("sort_index")
            item.pop("filter_active")
            item["trainable"] = bool(item["trainable"])
            item["external_active"] = (
                None if item["external_active"] is None else bool(item["external_active"])
            )
            item["trainability_message"] = "" if item["trainable"] else (
                "外部主数据下架、视觉分析缺失或同步版本过期，请到平台对接核对"
                if str(item["source_type"]).upper() == "EXTERNAL"
                else "当前算法类型暂不支持直接训练"
            )
            item["current_version"] = (
                {"id": item["current_version_id"],
                 "version_name": item.pop("current_version_name")}
                if item.pop("current_record_id") is not None else None
            )
            item.pop("current_version_name", None)
            latest_id = item.pop("latest_created_version_id", None)
            latest_name = item.pop("latest_created_version_name", None)
            item["latest_created_version"] = (
                {"id": str(latest_id), "version_name": str(latest_name or "")}
                if latest_id else None
            )
            item["versions_deferred"] = True
            items.append(item)
        return {
            "project_id": self.project_id,
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "algorithm_revision": revision,
            "filter_options": options,
            "categories": [
                {
                    "id": str(item.get("categoryId", item.get("id", ""))),
                    "name": str(item.get("categoryName", item.get("name", ""))),
                    "parentId": str(item.get("parentId") or ""),
                }
                for item in categories
            ],
        }

    @staticmethod
    def _asset_page(page: int, page_size: int) -> None:
        if (
            type(page) is not int or page < 1
            or type(page_size) is not int or not 1 <= page_size <= 50
        ):
            raise PlatformError("ASSET_INVALID_QUERY", "分页范围非法", "", status_code=422)

    def is_initialized(self) -> bool:
        """A PostgreSQL provider is initialized once its schema is ready.

        Unlike SQLite there is no per-project file to look for; schema/admission
        failures raise instead of being reported as "no catalog".
        """
        return True
    def revision(self) -> int:
        with self._read() as cursor:
            return self._revision(cursor)

    def _revision(self, cursor) -> int:
        cursor.execute(
            "SELECT algorithm_revision FROM w5_algorithm.store_revision WHERE project_id=%s",
            (self.project_id,),
        )
        row = cursor.fetchone()
        return max(0, int(row["algorithm_revision"])) if row else 0

    def _bump_revision(self, cursor) -> int:
        cursor.execute(
            "INSERT INTO w5_algorithm.store_revision(project_id,algorithm_revision,updated_at) "
            "VALUES(%s,1,now()) ON CONFLICT(project_id) DO UPDATE "
            "SET algorithm_revision=w5_algorithm.store_revision.algorithm_revision+1,"
            "updated_at=now() RETURNING algorithm_revision",
            (self.project_id,),
        )
        return int(cursor.fetchone()["algorithm_revision"])

    def algorithm_revision(self, algorithm_id: str) -> int:
        """D4: the per-algorithm revision, identical to the SQLite authority."""
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT algorithm_revision FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, str(algorithm_id)),
            )
            row = cursor.fetchone()
        if row is None:
            raise PlatformError(
                "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                "请刷新算法列表后重试。", 404,
            )
        return int(row["algorithm_revision"])

    def _bump_algorithm_revision(self, cursor, algorithm_id: str) -> int:
        """Move one algorithm's revision inside the caller's write transaction."""
        cursor.execute(
            "UPDATE w5_algorithm.algorithm "
            "SET algorithm_revision = algorithm_revision + 1 "
            "WHERE project_id=%s AND id=%s RETURNING algorithm_revision",
            (self.project_id, str(algorithm_id)),
        )
        row = cursor.fetchone()
        if row is None:
            raise PlatformError(
                "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                "请刷新算法列表后重试。", 404,
            )
        return int(row["algorithm_revision"])

    def migration_status(self) -> dict[str, Any]:
        with self._read() as cursor:
            cursor.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM w5_algorithm.algorithm WHERE project_id=%s) AS algorithms,"
                "(SELECT COUNT(*) FROM w5_algorithm.algorithm_version "
                " WHERE project_id=%s) AS versions,"
                "(SELECT COUNT(*) FROM w5_algorithm.algorithm_external_analysis "
                " WHERE project_id=%s) AS analyses",
                (self.project_id, self.project_id, self.project_id),
            )
            counts = cursor.fetchone()
            revision = self._revision(cursor)
        return {
            "backend": PROVIDER_POSTGRESQL,
            "project_id": self.project_id,
            "algorithm_count": int(counts["algorithms"]),
            "version_count": int(counts["versions"]),
            "external_analysis_count": int(counts["analyses"]),
            "algorithm_revision": revision,
        }

    # -- reads -------------------------------------------------------------
    def read_all(self, *, summary_only: bool = False) -> list[dict]:
        self.ensure_ready()
        with self._read() as cursor:
            algorithms = self._read_all_rows(cursor, summary_only=summary_only)
        return algorithms

    def _read_all_rows(self, cursor, *, summary_only: bool) -> list[dict]:
        cursor.execute(
            f"SELECT {ALGORITHM_COLUMNS} FROM w5_algorithm.algorithm "
            "WHERE project_id=%s ORDER BY sort_index ASC, created_at DESC NULLS LAST, id ASC",
            (self.project_id,),
        )
        algorithm_rows = cursor.fetchall()
        if not algorithm_rows:
            return []
        cursor.execute(
            f"SELECT {_qualified_columns(VERSION_COLUMNS, 'versions.')} "
            "FROM w5_algorithm.algorithm_version AS versions "
            "WHERE versions.project_id=%s "
            "ORDER BY versions.algorithm_id ASC, versions.sort_index ASC, versions.id ASC",
            (self.project_id,),
        )
        version_rows = cursor.fetchall()
        cursor.execute(
            f"SELECT {_qualified_columns(ANALYSIS_COLUMNS, 'analyses.')} "
            "FROM w5_algorithm.algorithm_external_analysis AS analyses "
            "WHERE analyses.project_id=%s "
            "ORDER BY analyses.algorithm_id ASC, analyses.sort_index ASC, "
            "analyses.external_analysis_id ASC",
            (self.project_id,),
        )
        analysis_rows = cursor.fetchall()
        versions_by_algorithm: dict[str, list[dict]] = {}
        for version_row in version_rows:
            row = dict(version_row)
            if summary_only:
                row = _summary_version_row(row)
            versions_by_algorithm.setdefault(str(row["algorithm_id"]), []).append(row)
        analyses_by_algorithm: dict[str, list[dict]] = {}
        for analysis_row in analysis_rows:
            row = dict(analysis_row)
            analyses_by_algorithm.setdefault(str(row["algorithm_id"]), []).append(row)
        result: list[dict] = []
        for raw in algorithm_rows:
            row = dict(raw)
            algorithm_id = str(row["id"])
            item = _json_object(row["payload_json"])
            item.update({
                "id": row["id"],
                "name": row["name"],
                "remark": row["remark"] or "",
                "industry": row["industry"] or "",
                "algorithm_type": row["algorithm_type"] or "",
                "current_version_id": row["current_version_id"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            })
            _PROJECTION._overlay_optional(item, row, (
                "source_type", "provider_type", "external_product_id", "external_product_code",
                "external_category_id", "external_analysis_id", "external_active",
                "master_data_readonly", "external_last_synced_at",
            ))
            if str(item.get("source_type") or "").upper() == "EXTERNAL":
                item.setdefault("external_analysis_id", "")
            item["versions"] = [
                _PROJECTION._version_from_row(value)
                for value in versions_by_algorithm.get(algorithm_id, [])
            ]
            if summary_only:
                item["versions_compact"] = True
            analyses = analyses_by_algorithm.get(algorithm_id, [])
            if analyses:
                item["external_analyses"] = [
                    _PROJECTION._analysis_from_row(value) for value in analyses
                ]
                item["external_analysis_ids"] = _PROJECTION._trainable_analysis_ids(item, analyses)
            elif str(item.get("source_type") or "").upper() == "EXTERNAL":
                item.setdefault("external_analysis_ids", [])
            item.setdefault("version_operations", [])
            result.append(item)
        return result

    def read_one(self, algorithm_id: str) -> dict | None:
        self.ensure_ready()
        with self._read() as cursor:
            return self._read_one(cursor, algorithm_id)

    def _read_one(self, cursor, algorithm_id: str) -> dict | None:
        cursor.execute(
            f"SELECT {ALGORITHM_COLUMNS} FROM w5_algorithm.algorithm "
            "WHERE project_id=%s AND id=%s",
            (self.project_id, str(algorithm_id)),
        )
        raw = cursor.fetchone()
        if raw is None:
            return None
        row = dict(raw)
        item = _json_object(row["payload_json"])
        item.update({
            "id": row["id"], "name": row["name"], "remark": row["remark"] or "",
            "industry": row["industry"] or "", "algorithm_type": row["algorithm_type"] or "",
            "current_version_id": row["current_version_id"], "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
        _PROJECTION._overlay_optional(item, row, (
            "source_type", "provider_type", "external_product_id", "external_product_code",
            "external_category_id", "external_analysis_id", "external_active",
            "master_data_readonly", "external_last_synced_at",
        ))
        if str(item.get("source_type") or "").upper() == "EXTERNAL":
            item.setdefault("external_analysis_id", "")
        cursor.execute(
            f"SELECT {VERSION_COLUMNS} FROM w5_algorithm.algorithm_version "
            "WHERE project_id=%s AND algorithm_id=%s ORDER BY sort_index ASC, id ASC",
            (self.project_id, str(algorithm_id)),
        )
        versions = [dict(value) for value in cursor.fetchall()]
        item["versions"] = [_PROJECTION._version_from_row(value) for value in versions]
        cursor.execute(
            f"SELECT {ANALYSIS_COLUMNS} FROM w5_algorithm.algorithm_external_analysis "
            "WHERE project_id=%s AND algorithm_id=%s "
            "ORDER BY sort_index ASC, external_analysis_id ASC",
            (self.project_id, str(algorithm_id)),
        )
        analyses = [dict(value) for value in cursor.fetchall()]
        if analyses:
            item["external_analyses"] = [
                _PROJECTION._analysis_from_row(value) for value in analyses
            ]
            item["external_analysis_ids"] = _PROJECTION._trainable_analysis_ids(item, analyses)
        elif str(item.get("source_type") or "").upper() == "EXTERNAL":
            item.setdefault("external_analysis_ids", [])
        item.setdefault("version_operations", [])
        return item

    def exists(self, algorithm_id: str) -> bool:
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, str(algorithm_id)),
            )
            return cursor.fetchone() is not None

    def training_version_refs(self, task_id: str) -> list[tuple[str, str]]:
        self.ensure_ready()
        with self._read() as cursor:
            cursor.execute(
                "SELECT versions.algorithm_id, versions.id "
                "FROM w5_algorithm.algorithm_version AS versions "
                "WHERE versions.project_id=%s AND versions.training_job_id=%s "
                "ORDER BY versions.algorithm_id, versions.id",
                (self.project_id, str(task_id)),
            )
            return [(str(row["algorithm_id"]), str(row["id"])) for row in cursor.fetchall()]

    # -- write helpers -----------------------------------------------------
    @staticmethod
    def _algorithm_payload(item: Mapping[str, Any]) -> dict:
        payload = dict(item)
        payload.pop("versions", None)
        payload.pop("external_analyses", None)
        # The per-algorithm revision is authoritative column state; a caller may
        # never smuggle its own value into the stored payload.
        payload.pop("algorithm_revision", None)
        for key in (
            "id", "name", "remark", "industry", "algorithm_type", "current_version_id",
            "source_type", "provider_type", "external_product_id", "external_product_code",
            "external_category_id", "external_analysis_id", "external_active",
            "master_data_readonly", "external_last_synced_at", "created_at", "updated_at",
        ):
            payload.pop(key, None)
        return payload

    def refuse_retired_version_mutation(self, algorithm_id: str, version_id: str) -> None:
        # The admitted transaction checks writer generation before reading
        # either retirement fact. It ends before the caller starts work.
        with self._write() as cursor:
            cursor.execute(
                "SELECT state FROM w5_algorithm.version_retirement_tombstones"
                " WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            retired = cursor.fetchone()
            if retired is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_RETIRED", "算法版本已退役",
                    f"{version_id}:{retired['state']}", "请刷新算法版本列表。", 409,
                )
            self._refuse_active_retirement(cursor, algorithm_id)

    def _refuse_active_retirement(self, cursor, algorithm_id: str | None = None) -> None:
        query = (
            "SELECT operation_id,gate_state FROM w5_algorithm.version_retirements"
            " WHERE project_id=%s AND gate_state<>''"
        )
        params = (self.project_id,)
        if algorithm_id is not None:
            query += " AND algorithm_id=%s"
            params += (algorithm_id,)
        cursor.execute(query + " LIMIT 1", params)
        gate = cursor.fetchone()
        if gate is not None:
            raise PlatformError(
                "RETIREMENT_IN_PROGRESS", "算法版本正在退役",
                f"{gate['operation_id']}:{gate['gate_state']}",
                "请等待退役操作收敛后重试。", 409,
            )

    def _refuse_retired_identity(self, cursor, algorithm_id: str) -> None:
        """A retired stable identity is never reused, by any insert path."""
        cursor.execute(
            "SELECT 1 FROM w5_algorithm.version_retirement_tombstones"
            " WHERE project_id=%s AND algorithm_id=%s LIMIT 1",
            (self.project_id, str(algorithm_id)),
        )
        if cursor.fetchone() is not None:
            raise PlatformError(
                "ALGORITHM_IDENTITY_RETIRED",
                "算法身份已退役，禁止重新创建",
                str(algorithm_id),
                "退役身份不会被复用；请使用新的稳定身份。",
                409,
            )

    def _insert_algorithm(self, cursor, item: Mapping[str, Any], sort_index: int) -> None:
        self._refuse_retired_identity(cursor, str(item.get("id")))
        cursor.execute(
            "INSERT INTO w5_algorithm.algorithm (id,project_id,name,remark,industry,"
            "algorithm_type,current_version_id,source_type,provider_type,external_product_id,"
            "external_product_code,external_category_id,external_analysis_id,external_active,"
            "master_data_readonly,external_last_synced_at,created_at,updated_at,sort_index,payload)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
            (
                str(item.get("id")), self.project_id, str(item.get("name") or ""),
                str(item.get("remark") or ""), str(item.get("industry") or ""),
                str(item.get("algorithm_type") or ""), _nullable_text(item.get("current_version_id")),
                _nullable_text(item.get("source_type")), _nullable_text(item.get("provider_type")),
                _nullable_text(item.get("external_product_id")),
                _nullable_text(item.get("external_product_code")),
                _nullable_text(item.get("external_category_id")),
                _nullable_text(item.get("external_analysis_id")),
                _pg_bool(_nullable_bool(item.get("external_active"))),
                _pg_bool(_nullable_bool(item.get("master_data_readonly"))),
                _nullable_text(item.get("external_last_synced_at")),
                _nullable_text(item.get("created_at")), _nullable_text(item.get("updated_at")),
                int(sort_index), _dumps(self._algorithm_payload(item)),
            ),
        )

    def _update_algorithm(self, cursor, item: Mapping[str, Any]) -> None:
        cursor.execute(
            "UPDATE w5_algorithm.algorithm SET name=%s,remark=%s,industry=%s,algorithm_type=%s,"
            "current_version_id=%s,source_type=%s,provider_type=%s,external_product_id=%s,"
            "external_product_code=%s,external_category_id=%s,external_analysis_id=%s,"
            "external_active=%s,master_data_readonly=%s,external_last_synced_at=%s,created_at=%s,"
            "updated_at=%s,payload=%s::jsonb WHERE project_id=%s AND id=%s",
            (
                str(item.get("name") or ""), str(item.get("remark") or ""),
                str(item.get("industry") or ""), str(item.get("algorithm_type") or ""),
                _nullable_text(item.get("current_version_id")),
                _nullable_text(item.get("source_type")), _nullable_text(item.get("provider_type")),
                _nullable_text(item.get("external_product_id")),
                _nullable_text(item.get("external_product_code")),
                _nullable_text(item.get("external_category_id")),
                _nullable_text(item.get("external_analysis_id")),
                _pg_bool(_nullable_bool(item.get("external_active"))),
                _pg_bool(_nullable_bool(item.get("master_data_readonly"))),
                _nullable_text(item.get("external_last_synced_at")),
                _nullable_text(item.get("created_at")), _nullable_text(item.get("updated_at")),
                _dumps(self._algorithm_payload(item)), self.project_id, str(item.get("id")),
            ),
        )

    def _insert_version(
        self,
        cursor,
        algorithm_id: str,
        version: Mapping[str, Any],
        sort_index: int,
        *,
        allow_legacy_remote_fields: bool = False,
        retirement_validated: bool = False,
    ) -> None:
        version = _canonical_training_version(version)
        if not allow_legacy_remote_fields:
            AlgorithmSqlStore._reject_legacy_remote_field_mutation(version)
        external_id = str(version.get("external_version_id") or "").strip()
        if external_id and not retirement_validated:
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.version_retirement_tombstones"
                " WHERE project_id=%s AND external_algo_version_id=%s LIMIT 1",
                (self.project_id, external_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_RETIRED", "外部算法版本已退役", external_id,
                    "请同步当前存续版本。", 409,
                )
        cursor.execute(
            "INSERT INTO w5_algorithm.algorithm_version (project_id,id,algorithm_id,"
            "version_name,version_no,training_job_id,framework,training_status,stored_path,"
            "model_name,artifact_verified,trainable,external_analysis_id,external_algo_version_id,"
            "external_publish_status,created_at,finished_at,sort_index,payload)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
            (
                self.project_id, str(version.get("id")), algorithm_id,
                _nullable_text(version.get("version_name")),
                _nullable_text(version.get("version_no")),
                _nullable_text(version.get("task_id") or version.get("job_id") or version.get("training_job_id")),
                _nullable_text(version.get("framework")),
                _nullable_text(version.get("training_status") or version.get("status")),
                _nullable_text(version.get("stored_path")),
                _nullable_text(version.get("model_name")),
                _pg_bool(_nullable_bool(version.get("artifact_verified"))),
                _pg_bool(_nullable_bool(version.get("trainable"))),
                _nullable_text(version.get("external_analysis_id")),
                _nullable_text(version.get("external_algo_version_id")),
                _nullable_text(version.get("external_publish_status")),
                _nullable_text(version.get("created_at")),
                _nullable_text(version.get("finished_at")),
                int(sort_index), _dumps(dict(version)),
            ),
        )

    def _update_version(
        self,
        cursor,
        algorithm_id: str,
        version: Mapping[str, Any],
        sort_index: int,
        *,
        preserved_legacy_remote_fields: Mapping[str, Any],
    ) -> None:
        preserved = dict(version)
        for field in _LEGACY_REMOTE_VERSION_FIELDS:
            value = preserved_legacy_remote_fields.get(field)
            if value is None:
                preserved.pop(field, None)
            else:
                preserved[field] = value
        cursor.execute(
            "DELETE FROM w5_algorithm.algorithm_version "
            "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
            (self.project_id, algorithm_id, str(version.get("id"))),
        )
        self._insert_version(
            cursor, algorithm_id, preserved, sort_index, allow_legacy_remote_fields=True
        )

    def _replace_analyses(self, cursor, algorithm_id: str, item: Mapping[str, Any]) -> None:
        cursor.execute(
            "DELETE FROM w5_algorithm.algorithm_external_analysis "
            "WHERE project_id=%s AND algorithm_id=%s",
            (self.project_id, algorithm_id),
        )
        analyses = [dict(a) for a in (item.get("external_analyses") or []) if isinstance(a, Mapping)]
        if not analyses:
            analyses = [
                {"analysis_id": str(value)}
                for value in (item.get("external_analysis_ids") or [])
                if str(value or "").strip()
            ]
        default_analysis_id = str(item.get("external_analysis_id") or "")
        seen: set[str] = set()
        for index, analysis in enumerate(analyses):
            analysis_id = str(analysis.get("analysis_id") or analysis.get("analysisId") or "").strip()
            if not analysis_id or analysis_id in seen:
                continue
            seen.add(analysis_id)
            compute_platform_ids = (
                analysis.get("compute_platform_ids") or analysis.get("computePlatformIds") or []
            )
            cursor.execute(
                "INSERT INTO w5_algorithm.algorithm_external_analysis "
                "(project_id,algorithm_id,external_analysis_id,analysis_name,analysis_type,"
                "is_default,active,compute_platform_ids,sort_index,payload)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s::jsonb)",
                (
                    self.project_id, algorithm_id, analysis_id,
                    _nullable_text(analysis.get("analysis_name") or analysis.get("analysisName")),
                    _nullable_text(analysis.get("analysis_type") or analysis.get("analysisType")),
                    analysis_id == default_analysis_id,
                    _analysis_is_active(analysis),
                    _dumps(list(compute_platform_ids)
                           if isinstance(compute_platform_ids, (list, tuple, set)) else []),
                    index, _dumps(analysis),
                ),
            )

    # -- writes ------------------------------------------------------------
    def replace_all(self, algorithms: Sequence[Mapping[str, Any]]) -> None:
        self.ensure_ready()
        rows = [dict(item) for item in algorithms]
        ids = [str(item.get("id") or "").strip() for item in rows]
        if any(not value for value in ids):
            raise PlatformError(
                "ALGORITHM_ID_REQUIRED",
                "算法数据缺少 ID，无法写入数据库",
                "SQL 迁移要求每个算法都保留原有稳定 ID。",
                "请修复 algorithms.json 中缺失 ID 的记录后重新迁移。",
                409,
            )
        if len(set(ids)) != len(ids):
            raise PlatformError(
                "ALGORITHM_ID_DUPLICATED",
                "算法 ID 重复，无法写入数据库",
                "algorithms.json 中存在重复算法 ID。",
                "请先修复重复 ID，避免历史训练关系串联错误。",
                409,
            )
        with self._write() as cursor:
            self._refuse_active_retirement(cursor)
            cursor.execute(
                "SELECT id,external_algo_version_id,external_publish_status "
                "FROM w5_algorithm.algorithm_version WHERE project_id=%s",
                (self.project_id,),
            )
            preserved = {
                str(row["id"]): {
                    field: row[field] for field in _LEGACY_REMOTE_VERSION_FIELDS
                }
                for row in cursor.fetchall()
            }
            # D4: a bulk replacement must not reset an existing algorithm's
            # revision. The prior content is kept so a changed row still moves
            # forward instead of keeping a revision that no longer describes it.
            cursor.execute(
                "SELECT id,algorithm_revision FROM w5_algorithm.algorithm "
                "WHERE project_id=%s",
                (self.project_id,),
            )
            existing_rows = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                "SELECT algorithm_id,version_id,external_algo_version_id "
                "FROM w5_algorithm.version_retirement_tombstones WHERE project_id=%s",
                (self.project_id,),
            )
            validate_retirement_replacement(
                rows, {str(row["id"]) for row in existing_rows}, cursor.fetchall(),
            )
            before = {
                str(row["id"]): (
                    int(row["algorithm_revision"] or 0),
                    self._read_one(cursor, str(row["id"])),
                )
                for row in existing_rows
            }
            self._delete_graph(cursor)
            version_ids: set[str] = set()
            for index, item in enumerate(rows):
                algorithm_id = str(item["id"])
                versions = [
                    _canonical_training_version(value)
                    for value in (item.get("versions") or [])
                    if isinstance(value, Mapping)
                ]
                analyses = [
                    dict(value) for value in (item.get("external_analyses") or [])
                    if isinstance(value, Mapping)
                ]
                payload = dict(item)
                payload.pop("versions", None)
                payload.pop("external_analyses", None)
                self._insert_algorithm_row(cursor, item, payload, index)
                for version_index, version in enumerate(versions):
                    version_id = str(version.get("id") or "").strip()
                    if not version_id:
                        raise PlatformError(
                            "ALGORITHM_VERSION_ID_REQUIRED",
                            "算法版本缺少 ID，无法迁移",
                            f"算法 {algorithm_id} 存在没有 ID 的版本。",
                            "请先修复历史版本数据后重新迁移。",
                            409,
                        )
                    if version_id in version_ids:
                        raise PlatformError(
                            "ALGORITHM_VERSION_ID_DUPLICATED",
                            "算法版本 ID 重复，无法迁移",
                            version_id,
                            "请修复重复版本 ID，避免转换、发布和报告引用错误。",
                            409,
                        )
                    version_ids.add(version_id)
                    current = preserved.get(version_id) or {}
                    for field in _LEGACY_REMOTE_VERSION_FIELDS:
                        value = current.get(field)
                        if value is None:
                            version.pop(field, None)
                        else:
                            version[field] = value
                    self._insert_version(
                        cursor, algorithm_id, version, version_index,
                        allow_legacy_remote_fields=True,
                        retirement_validated=True,
                    )
                self._replace_analyses(
                    cursor, algorithm_id, {**item, "external_analyses": analyses}
                )
            self._restore_algorithm_revisions(cursor, before)
            self._bump_revision(cursor)

    def _restore_algorithm_revisions(self, cursor, before) -> None:
        for algorithm_id, (revision, previous) in before.items():
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            if cursor.fetchone() is None:
                # Removed by the replacement; its stable identity is not reused.
                continue
            current = self._read_one(cursor, algorithm_id)
            moved = revision + (1 if _business_change(previous, current) else 0)
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET algorithm_revision=%s "
                "WHERE project_id=%s AND id=%s",
                (moved, self.project_id, algorithm_id),
            )

    def _insert_algorithm_row(
        self, cursor, item: Mapping[str, Any], payload: Mapping[str, Any], sort_index: int
    ) -> None:
        cursor.execute(
            "INSERT INTO w5_algorithm.algorithm (id,project_id,name,remark,industry,"
            "algorithm_type,current_version_id,source_type,provider_type,external_product_id,"
            "external_product_code,external_category_id,external_analysis_id,external_active,"
            "master_data_readonly,external_last_synced_at,created_at,updated_at,sort_index,payload)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
            (
                str(item["id"]), self.project_id, str(item.get("name") or ""),
                str(item.get("remark") or ""), str(item.get("industry") or ""),
                str(item.get("algorithm_type") or ""), _nullable_text(item.get("current_version_id")),
                _nullable_text(item.get("source_type")), _nullable_text(item.get("provider_type")),
                _nullable_text(item.get("external_product_id")),
                _nullable_text(item.get("external_product_code")),
                _nullable_text(item.get("external_category_id")),
                _nullable_text(item.get("external_analysis_id")),
                _pg_bool(_nullable_bool(item.get("external_active"))),
                _pg_bool(_nullable_bool(item.get("master_data_readonly"))),
                _nullable_text(item.get("external_last_synced_at")),
                _nullable_text(item.get("created_at")), _nullable_text(item.get("updated_at")),
                int(sort_index), _dumps(dict(payload)),
            ),
        )

    def _delete_graph(self, cursor) -> None:
        cursor.execute(
            "DELETE FROM w5_algorithm.algorithm_version WHERE project_id=%s",
            (self.project_id,),
        )
        cursor.execute(
            "DELETE FROM w5_algorithm.algorithm_external_analysis WHERE project_id=%s",
            (self.project_id,),
        )
        cursor.execute(
            "DELETE FROM w5_algorithm.algorithm WHERE project_id=%s", (self.project_id,)
        )

    def create_algorithm(self, item: Mapping[str, Any]) -> dict:
        self.ensure_ready()
        value = dict(item)
        algorithm_id = str(value.get("id") or "").strip()
        name = str(value.get("name") or "").strip()
        if not algorithm_id or not name:
            raise PlatformError(
                "ALGORITHM_ID_REQUIRED", "算法数据不完整",
                "创建算法需要稳定 ID 和名称。", "请刷新后重试。", 409,
            )
        with self._write() as cursor:
            cursor.execute(
                "SELECT id FROM w5_algorithm.algorithm WHERE project_id=%s "
                "AND lower(trim(name))=lower(trim(%s)) LIMIT 1",
                (self.project_id, name),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_NAME_EXISTS", "算法名称已存在",
                    f"当前项目中已经存在名为“{name}”的算法。",
                    "请使用不同名称，或编辑已有算法。", 409,
                )
            cursor.execute(
                "SELECT COALESCE(MIN(sort_index),0)-1 AS next FROM w5_algorithm.algorithm "
                "WHERE project_id=%s",
                (self.project_id,),
            )
            sort_index = int(cursor.fetchone()["next"])
            self._insert_algorithm(cursor, value, sort_index)
            self._replace_analyses(cursor, algorithm_id, value)
            self._bump_revision(cursor)
        return value

    def patch_algorithm(
        self, algorithm_id: str, patch: Mapping[str, Any], *, replace_analyses: bool = False
    ) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        with self._write() as cursor:
            existing = self._read_one(cursor, algorithm_id)
            if existing is None:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            self._refuse_active_retirement(cursor, algorithm_id)
            merged = dict(existing)
            merged.update(dict(patch))
            proposed_name = str(merged.get("name") or "").strip()
            cursor.execute(
                "SELECT id FROM w5_algorithm.algorithm WHERE project_id=%s AND id<>%s "
                "AND lower(trim(name))=lower(trim(%s)) LIMIT 1",
                (self.project_id, algorithm_id, proposed_name),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_NAME_EXISTS", "算法名称已存在",
                    f"算法名称“{proposed_name}”已被使用。", "请使用不同名称。", 409,
                )
            self._update_algorithm(cursor, merged)
            if replace_analyses:
                self._replace_analyses(cursor, algorithm_id, merged)
            self._bump_revision(cursor)
            stored = self._read_one(cursor, algorithm_id)
            # A timestamp-only or no-op patch is not a business change and must
            # not invalidate a concurrent rollback plan.
            if _business_change(existing, stored):
                self._bump_algorithm_revision(cursor, algorithm_id)
        return merged

    def delete_algorithm(self, algorithm_id: str) -> None:
        self.ensure_ready()
        with self._write() as cursor:
            self._refuse_active_retirement(cursor, str(algorithm_id))
            cursor.execute(
                "DELETE FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, str(algorithm_id)),
            )
            if cursor.rowcount != 1:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            self._bump_revision(cursor)

    def attach_version(self, algorithm_id: str, version: Mapping[str, Any], *, make_current: bool = True) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        value = dict(version)
        version_id = str(value.get("id") or "").strip()
        if not version_id:
            raise PlatformError(
                "ALGORITHM_VERSION_ID_REQUIRED", "算法版本缺少 ID", algorithm_id,
                "请重新归档训练版本。", 409,
            )
        task_id = str(
            value.get("task_id") or value.get("job_id") or value.get("training_job_id") or ""
        ).strip()
        with self._write() as cursor:
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            if cursor.fetchone() is None:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            # A retired version keeps its tombstone forever: a late archive or a
            # retry that arrives after the retirement must not resurrect it.
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.version_retirement_tombstones "
                "WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_RETIRED", "版本已退役，禁止重新归档", version_id,
                    "该版本身份已永久退役，请基于当前版本重新训练。", 409,
                )
            cursor.execute(
                "SELECT operation_id,gate_state FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s AND gate_state<>'' "
                "AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                (self.project_id, algorithm_id),
            )
            gate = cursor.fetchone()
            if gate is not None:
                raise PlatformError(
                    "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止归档新版本",
                    f"{gate['operation_id']}:{gate['gate_state']}",
                    "请等待退役完成或处理该操作后再归档。", 409,
                )
            if task_id:
                cursor.execute(
                    "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                    "WHERE project_id=%s AND algorithm_id=%s AND training_job_id=%s LIMIT 1",
                    (self.project_id, algorithm_id, task_id),
                )
                duplicate = cursor.fetchone()
                if duplicate is not None:
                    return _PROJECTION._version_from_row(dict(duplicate))
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, version_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_ID_DUPLICATED", "算法版本 ID 已存在", version_id,
                    "请检查训练归档幂等状态。", 409,
                )
            cursor.execute(
                "SELECT COALESCE(MIN(sort_index),0)-1 AS next "
                "FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s",
                (self.project_id, algorithm_id),
            )
            sort_index = int(cursor.fetchone()["next"])
            self._insert_version(cursor, algorithm_id, value, sort_index)
            updated_at = str(value.get("finished_at") or value.get("created_at") or "") or None
            if make_current:
                cursor.execute(
                    "UPDATE w5_algorithm.algorithm SET current_version_id=%s,"
                    "updated_at=COALESCE(%s,updated_at) WHERE project_id=%s AND id=%s",
                    (version_id, updated_at, self.project_id, algorithm_id),
                )
            self._bump_revision(cursor)
            self._bump_algorithm_revision(cursor, algorithm_id)
        return value

    def attach_version_if_current(
        self,
        algorithm_id: str,
        version: Mapping[str, Any],
        *,
        expected_current_version_id: str | None,
    ) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        value = dict(version)
        version_id = str(value.get("id") or "").strip()
        if not version_id:
            raise PlatformError(
                "ALGORITHM_VERSION_ID_REQUIRED", "算法版本缺少 ID", algorithm_id,
                "请重新归档训练版本。", 409,
            )
        task_id = str(
            value.get("task_id") or value.get("job_id") or value.get("training_job_id") or ""
        ).strip()
        expected = str(expected_current_version_id or "").strip()
        with self._write() as cursor:
            cursor.execute(
                "SELECT current_version_id FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            algorithm_row = cursor.fetchone()
            if algorithm_row is None:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            # Same retirement guard as attach_version: the training-archive entry
            # must not write under a gate or resurrect a retired identity.
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.version_retirement_tombstones "
                "WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_RETIRED", "版本已退役，禁止重新归档", version_id,
                    "该版本身份已永久退役，请基于当前版本重新训练。", 409,
                )
            cursor.execute(
                "SELECT operation_id,gate_state FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s AND gate_state<>'' "
                "AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                (self.project_id, algorithm_id),
            )
            gate = cursor.fetchone()
            if gate is not None:
                raise PlatformError(
                    "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止归档新版本",
                    f"{gate['operation_id']}:{gate['gate_state']}",
                    "请等待退役完成或处理该操作后再归档。", 409,
                )
            if task_id:
                cursor.execute(
                    "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                    "WHERE project_id=%s AND algorithm_id=%s AND training_job_id=%s LIMIT 1",
                    (self.project_id, algorithm_id, task_id),
                )
                duplicate = cursor.fetchone()
                if duplicate is not None:
                    return _PROJECTION._version_from_row(dict(duplicate))
            bases = sorted({str(value.get(key) or "").strip() for key in ("base_version_id", "parent_version_id")} - {""})
            if bases:
                cursor.execute(
                    "SELECT version_id FROM w5_algorithm.version_retirement_tombstones "
                    "WHERE project_id=%s AND algorithm_id=%s AND version_id=ANY(%s) LIMIT 1",
                    (self.project_id, algorithm_id, bases),
                )
                retired_base = cursor.fetchone()
                if retired_base is not None:
                    raise PlatformError("ALGORITHM_VERSION_RETIRED", "训练基座版本已退役，禁止归档迟到结果", retired_base["version_id"],
                                        "请基于当前有效版本重新训练。", 409)
            persisted_current = str(algorithm_row["current_version_id"] or "").strip()
            if expected:
                if expected != persisted_current:
                    raise PlatformError(
                        "ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化",
                        f"训练任务基于 {expected}，当前实际版本为 {persisted_current}。",
                        "请保留该任务结果用于审计，并基于当前版本重新发起迭代训练。", 409,
                    )
                if not persisted_current:
                    cursor.execute(
                        "SELECT 1 FROM w5_algorithm.algorithm_version "
                        "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                        (self.project_id, algorithm_id, expected),
                    )
                    if cursor.fetchone() is None:
                        raise PlatformError(
                            "ALGORITHM_VERSION_CONFLICT", "训练基础版本已经不存在",
                            f"训练任务基于 {expected}，但该版本已被删除或回退清理。",
                            "请基于当前有效版本重新发起训练。", 409,
                        )
            else:
                cursor.execute(
                    "SELECT 1 FROM w5_algorithm.algorithm_version "
                    "WHERE project_id=%s AND algorithm_id=%s LIMIT 1",
                    (self.project_id, algorithm_id),
                )
                if persisted_current:
                    actual = persisted_current or "<legacy-inferred>"
                    raise PlatformError(
                        "ALGORITHM_VERSION_CONFLICT", "首训任务的算法版本状态已经变化",
                        f"任务创建时没有基础版本，当前已存在版本 {actual}。",
                        "请按迭代训练重新提交任务，不能让旧首训覆盖当前版本。", 409,
                    )
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, version_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_ID_DUPLICATED", "算法版本 ID 已存在", version_id,
                    "请检查训练归档幂等状态。", 409,
                )
            cursor.execute(
                "SELECT COALESCE(MIN(sort_index),0)-1 AS next "
                "FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s",
                (self.project_id, algorithm_id),
            )
            sort_index = int(cursor.fetchone()["next"])
            self._insert_version(cursor, algorithm_id, value, sort_index)
            updated_at = str(value.get("finished_at") or value.get("created_at") or "") or None
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET current_version_id=%s,"
                "updated_at=COALESCE(%s,updated_at) WHERE project_id=%s AND id=%s",
                (version_id, updated_at, self.project_id, algorithm_id),
            )
            self._bump_revision(cursor)
            self._bump_algorithm_revision(cursor, algorithm_id)
        return value

    def patch_version(
        self, algorithm_id: str, version_id: str, patch: Mapping[str, Any], *, now: str,
        expected: Mapping[str, Any] | None = None,
    ) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        version_id = str(version_id)
        AlgorithmSqlStore._reject_legacy_remote_field_mutation(patch)
        with self._write() as cursor:
            # A version under retirement (or already retired) must not be mutated
            # by a normal patch: the plan is bound to the content it saw.
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.version_retirement_tombstones "
                "WHERE project_id=%s AND algorithm_id=%s AND version_id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            if cursor.fetchone() is not None:
                raise PlatformError(
                    "ALGORITHM_VERSION_RETIRED", "版本已退役，禁止修改",
                    version_id, "退役版本保持不可变。", 409,
                )
            cursor.execute(
                "SELECT operation_id,gate_state FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND algorithm_id=%s AND gate_state<>'' "
                "AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                (self.project_id, algorithm_id),
            )
            gate = cursor.fetchone()
            if gate is not None:
                raise PlatformError(
                    "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止修改版本",
                    f"{gate['operation_id']}:{gate['gate_state']}",
                    "请等待退役完成或处理该操作后再修改。", 409,
                )
            cursor.execute(
                "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                "WHERE algorithm_id=%s AND id=%s",
                (algorithm_id, version_id),
            )
            raw = cursor.fetchone()
            if raw is None:
                cursor.execute(
                    "SELECT 1 FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                    (self.project_id, algorithm_id),
                )
                if cursor.fetchone() is None:
                    raise PlatformError(
                        "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                        "请刷新算法列表后重试。", 404,
                    )
                raise PlatformError(
                    "ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {version_id}。",
                    "请刷新版本列表后重试。", 404,
                )
            row = dict(raw)
            before_record = _PROJECTION._version_from_row(row)
            value = _PROJECTION._version_from_row(row)
            if expected and any(
                value.get(field) != wanted for field, wanted in expected.items()
            ):
                raise PlatformError(
                    "ALGORITHM_VERSION_CONFLICT", "版本已发生变化",
                    version_id, "请重新读取版本后重试。", 409,
                )
            value.update(dict(patch))
            value["updated_at"] = now
            self._update_version(
                cursor, algorithm_id, value, int(row["sort_index"]),
                preserved_legacy_remote_fields={
                    field: value.get(field) for field in _LEGACY_REMOTE_VERSION_FIELDS
                },
            )
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET updated_at=%s WHERE project_id=%s AND id=%s",
                (now, self.project_id, algorithm_id),
            )
            self._bump_revision(cursor)
            cursor.execute(
                "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                "WHERE algorithm_id=%s AND id=%s",
                (algorithm_id, version_id),
            )
            stored_row = cursor.fetchone()
            stored = (
                _PROJECTION._version_from_row(dict(stored_row))
                if stored_row is not None else None
            )
            if stored is not None and _business_change(before_record, stored):
                # ``updated_at`` is the only difference a no-op patch makes.
                self._bump_algorithm_revision(cursor, algorithm_id)
        return value

    def rollback_version(
        self,
        algorithm_id: str,
        target_version_id: str,
        *,
        expected_current_version_id: str,
        operation: Mapping[str, Any],
        now: str,
        delete_current_version: bool,
    ) -> dict | None:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        target_version_id = str(target_version_id)
        expected_current_version_id = str(expected_current_version_id)
        with self._write() as cursor:
            algorithm = self._read_one(cursor, algorithm_id)
            if algorithm is None:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            persisted_current = str(algorithm.get("current_version_id") or "")
            if persisted_current != expected_current_version_id:
                raise PlatformError(
                    "ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化",
                    f"请求基于 {expected_current_version_id}，当前实际版本为 {persisted_current}。",
                    "请刷新算法版本列表后重新确认。", 409,
                )
            cursor.execute(
                "SELECT 1 FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                (self.project_id, algorithm_id, target_version_id),
            )
            if cursor.fetchone() is None:
                raise PlatformError(
                    "ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在",
                    f"找不到版本 {target_version_id}。", "请刷新版本列表后重试。", 404,
                )
            # The hard product rule: only the adjacent surviving version may be
            # restored, checked before any pointer move or version deletion.
            from .algorithm_retirement_bridge import authoritative_previous_version_id

            cursor.execute(
                "SELECT id,version_no FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s",
                (self.project_id, algorithm_id),
            )
            previous = authoritative_previous_version_id(
                [dict(row) for row in cursor.fetchall()], expected_current_version_id,
            )
            if not previous:
                raise PlatformError(
                    "ALGORITHM_NO_PREVIOUS_VERSION", "没有可回退的上一相邻版本",
                    expected_current_version_id, "版本列表已变化，请刷新后重试。", 409,
                )
            if target_version_id != previous:
                raise PlatformError(
                    "ALGORITHM_CROSS_VERSION_ROLLBACK_FORBIDDEN",
                    "只允许回退到上一相邻存续版本",
                    f"target={target_version_id}; allowed={previous}",
                    "如需回退更多版本，请逐级执行。", 409,
                )
            cursor.execute(
                "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                (self.project_id, algorithm_id, expected_current_version_id),
            )
            current_row = cursor.fetchone()
            if current_row is None:
                raise PlatformError(
                    "ALGORITHM_VERSION_CONFLICT", "当前版本记录已发生变化",
                    expected_current_version_id, "请刷新后重试。", 409,
                )
            removed = (
                _PROJECTION._version_from_row(dict(current_row))
                if delete_current_version else None
            )
            cursor.execute(
                "SELECT payload::text AS payload_json FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            payload = _json_object(cursor.fetchone()["payload_json"])
            operations = list(payload.get("version_operations") or [])
            operations.append(dict(operation))
            payload["version_operations"] = operations
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET current_version_id=%s,updated_at=%s,"
                "payload=%s::jsonb WHERE project_id=%s AND id=%s",
                (target_version_id, now, _dumps(payload), self.project_id, algorithm_id),
            )
            if delete_current_version:
                cursor.execute(
                    "DELETE FROM w5_algorithm.algorithm_version "
                    "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                    (self.project_id, algorithm_id, expected_current_version_id),
                )
            self._bump_revision(cursor)
            self._bump_algorithm_revision(cursor, algorithm_id)
        return removed

    def delete_version_with_operation(
        self,
        algorithm_id: str,
        version_id: str,
        *,
        expected_current_version_id: str | None,
        operation: Mapping[str, Any],
        now: str,
    ) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        version_id = str(version_id)
        with self._write() as cursor:
            cursor.execute(
                "SELECT " + VERSION_COLUMNS + " FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            raw = cursor.fetchone()
            if raw is None:
                raise PlatformError(
                    "ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {version_id}。",
                    "请刷新版本列表后重试。", 404,
                )
            row = dict(raw)
            cursor.execute(
                "SELECT current_version_id,payload::text AS payload_json "
                "FROM w5_algorithm.algorithm WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            current = cursor.fetchone()
            if current is None:
                raise PlatformError(
                    "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                    "请刷新算法列表后重试。", 404,
                )
            persisted_current = str(current["current_version_id"] or "")
            if persisted_current != str(expected_current_version_id or ""):
                raise PlatformError(
                    "ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化",
                    f"请求基于 {expected_current_version_id}，当前实际版本为 {persisted_current}。",
                    "请刷新后重试。", 409,
                )
            if version_id == persisted_current:
                raise PlatformError(
                    "ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本",
                    f"版本 {version_id} 当前正在作为算法默认版本。",
                    "请先回退到另一个有效版本，再删除该版本。", 409,
                )
            payload = _json_object(current["payload_json"])
            operations = list(payload.get("version_operations") or [])
            operations.append(dict(operation))
            payload["version_operations"] = operations
            cursor.execute(
                "DELETE FROM w5_algorithm.algorithm_version "
                "WHERE project_id=%s AND algorithm_id=%s AND id=%s",
                (self.project_id, algorithm_id, version_id),
            )
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET updated_at=%s,payload=%s::jsonb "
                "WHERE project_id=%s AND id=%s",
                (now, _dumps(payload), self.project_id, algorithm_id),
            )
            self._bump_revision(cursor)
            self._bump_algorithm_revision(cursor, algorithm_id)
        return _PROJECTION._version_from_row(row)

    def update_version_operation(
        self, algorithm_id: str, operation_id: str, patch: Mapping[str, Any]
    ) -> None:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        with self._write() as cursor:
            cursor.execute(
                "SELECT payload::text AS payload_json FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND id=%s",
                (self.project_id, algorithm_id),
            )
            raw = cursor.fetchone()
            if raw is None:
                raise PlatformError(
                    "ALGORITHM_CLEANUP_STATE_LOST", "清理状态无法保存",
                    f"算法 {algorithm_id} 不存在。", "请检查版本操作审计。", 500,
                )
            payload = _json_object(raw["payload_json"])
            operations = list(payload.get("version_operations") or [])
            operation = next(
                (item for item in operations if str(item.get("id") or "") == str(operation_id)),
                None,
            )
            if operation is None:
                raise PlatformError(
                    "ALGORITHM_CLEANUP_STATE_LOST", "清理审计不存在",
                    f"找不到操作记录 {operation_id}。", "请检查算法版本操作审计。", 500,
                )
            operation.update(dict(patch))
            payload["version_operations"] = operations
            cursor.execute(
                "UPDATE w5_algorithm.algorithm SET payload=%s::jsonb "
                "WHERE project_id=%s AND id=%s",
                (_dumps(payload), self.project_id, algorithm_id),
            )
            self._bump_revision(cursor)
            self._bump_algorithm_revision(cursor, algorithm_id)

    def sync_external_algorithms(
        self, incoming: Mapping[str, Mapping[str, Any]], *, provider: str, synced_at: str, observe_absence: bool = True
    ) -> dict[str, int]:
        self.ensure_ready()
        provider = str(provider).upper()
        with self._write() as cursor:
            cursor.execute(
                "SELECT algorithm_id FROM w5_algorithm.version_retirements "
                "WHERE project_id=%s AND gate_state<>''",
                (self.project_id,),
            )
            gated = {str(row["algorithm_id"]) for row in cursor.fetchall()}
            cursor.execute(
                "SELECT id,external_product_id FROM w5_algorithm.algorithm "
                "WHERE project_id=%s AND upper(COALESCE(source_type,''))='EXTERNAL' "
                "AND upper(COALESCE(provider_type,''))=%s",
                (self.project_id, provider),
            )
            rows = [dict(row) for row in cursor.fetchall()]
            existing = {
                str(row["external_product_id"] or ""): str(row["id"])
                for row in rows if row["external_product_id"]
            }
            added = updated = unchanged = 0
            for product_id, master_raw in incoming.items():
                master = dict(master_raw)
                master.update(
                    external_deletion_status="NORMAL", external_deletion_since="",
                    external_deletion_reason="", external_cleanup_operation_id="",
                )
                algorithm_id = existing.get(str(product_id))
                if algorithm_id in gated:
                    unchanged += 1
                    continue
                if not algorithm_id:
                    item = {
                        **master,
                        "current_version_id": None,
                        "version_operations": [],
                        "versions": [],
                        "external_last_synced_at": synced_at,
                        "created_at": synced_at,
                        "updated_at": synced_at,
                    }
                    cursor.execute(
                        "SELECT COALESCE(MIN(sort_index),0)-1 AS next "
                        "FROM w5_algorithm.algorithm WHERE project_id=%s",
                        (self.project_id,),
                    )
                    sort_index = int(cursor.fetchone()["next"])
                    self._insert_algorithm(cursor, item, sort_index)
                    self._replace_analyses(cursor, str(item["id"]), item)
                    added += 1
                    continue
                current = self._read_one(cursor, algorithm_id)
                if current is None:
                    continue
                if current.get("external_delete_pending") is True:
                    unchanged += 1
                    continue
                if current.get("external_deletion_status") == "SUSPECTED_DELETED":
                    master["external_deletion_history"] = [
                        *(current.get("external_deletion_history") or []),
                        {"state": "NORMAL", "observed_at": synced_at, "source": "product_reappeared"},
                    ]
                compare_ignored = {
                    "id", "current_version_id", "versions", "version_operations",
                    "created_at", "updated_at", "external_last_synced_at",
                }
                list_fields = {
                    "external_analyses", "external_analysis_ids", "external_compute_platform_ids",
                }

                def comparable(key: str, value: Any) -> Any:
                    if key == "external_analyses":
                        values = [
                            dict(row) for row in (value or []) if isinstance(row, Mapping)
                        ]
                        return sorted(
                            values,
                            key=lambda row: (
                                str(row.get("analysis_id") or row.get("analysisId") or ""),
                                _dumps(row),
                            ),
                        )
                    if key in list_fields:
                        return sorted(str(item) for item in (value or []))
                    return value

                changed = any(
                    comparable(key, current.get(key)) != comparable(key, value)
                    for key, value in master.items()
                    if key not in compare_ignored
                )
                merged = dict(current)
                merged.update(master)
                merged["id"] = algorithm_id
                merged["external_last_synced_at"] = synced_at
                if changed:
                    merged["updated_at"] = synced_at
                    self._update_algorithm(cursor, merged)
                    self._replace_analyses(cursor, algorithm_id, merged)
                    self._bump_algorithm_revision(cursor, algorithm_id)
                    updated += 1
                else:
                    cursor.execute(
                        "UPDATE w5_algorithm.algorithm SET external_last_synced_at=%s "
                        "WHERE project_id=%s AND id=%s",
                        (synced_at, self.project_id, algorithm_id),
                    )
                    unchanged += 1
            incoming_ids = {str(key) for key in incoming}
            suspected = 0
            new_suspicions = 0
            for row in rows:
                product_id = str(row["external_product_id"] or "")
                if not observe_absence or product_id in incoming_ids or str(row["id"]) in gated:
                    continue
                current = self._read_one(cursor, str(row["id"]))
                if current is None or current.get("external_delete_pending") is True:
                    continue
                suspicion_changed = False
                if current.get("external_deletion_status") != "SUSPECTED_DELETED":
                    new_suspicions += 1
                    suspicion_changed = True
                    current.update(
                        external_deletion_status="SUSPECTED_DELETED",
                        external_deletion_since=synced_at,
                        external_deletion_reason=(
                            "本次产品列表未包含该产品；缺少权威删除证据，保留全部成果"
                        ),
                    )
                    current["external_deletion_history"] = [
                        *(current.get("external_deletion_history") or []),
                        {
                            "state": "SUSPECTED_DELETED", "observed_at": synced_at,
                            "source": "product_list_observation", "authoritative": False,
                        },
                    ]
                current["external_deletion_checked_at"] = synced_at
                self._update_algorithm(cursor, current)
                if suspicion_changed:
                    # The suspicion is business state, not observation metadata.
                    self._bump_algorithm_revision(cursor, str(row["id"]))
                suspected += 1
            if added or updated or new_suspicions:
                self._bump_revision(cursor)
        return {
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "suspected_deleted": suspected,
            "deleted": 0,
            "inactivated": 0,
            "total": len(incoming),
        }

    # -- presentation projections that are still not ported -----------------
    # Every presentation projection is implemented above; this class declares no
    # remaining gap. If a projection is ever removed, add it back here *and*
    # remove the real definition, never shadow it with a second stub.



def _summary_version_row(row: dict[str, Any]) -> dict[str, Any]:
    """Same compact payload the SQLite ``summary_only`` projection extracts."""
    payload = _json_object(row["payload_json"])
    evaluation = payload.get("evaluation")
    compact = {
        "metrics": payload.get("metrics"),
        "map50": payload.get("map50"),
        "mAP50": payload.get("mAP50"),
        "training_lineage": payload.get("training_lineage"),
        "iteration_decision": payload.get("iteration_decision"),
        "confirmed_iteration_action": payload.get("confirmed_iteration_action"),
        "metric_credibility": payload.get("metric_credibility"),
        "evaluation": None,
    }
    if isinstance(evaluation, dict):
        compact["evaluation"] = {
            "status": evaluation.get("status"),
            "evaluation_id": evaluation.get("evaluation_id"),
            "metrics": evaluation.get("metrics"),
        }
    value = dict(row)
    value["payload_json"] = _dumps(compact)
    return value


def _decode_json(text: Any, *, expect: type) -> Any:
    try:
        value = json.loads(text or ("{}" if expect is dict else "[]"))
    except (TypeError, ValueError) as error:
        raise AlgorithmRepositoryError(
            "ALGORITHM_PG_JSON_INVALID",
            "PostgreSQL algorithm JSON field is not valid JSON",
            detail=str(error),
        ) from error
    if not isinstance(value, expect):
        raise AlgorithmRepositoryError(
            "ALGORITHM_PG_JSON_TYPE_INVALID",
            "PostgreSQL algorithm JSON field has an unexpected type",
            detail=f"expected={expect.__name__} actual={type(value).__name__}",
        )
    return value


def export_target_snapshot(
    connection, project_id: str, *, include_cleanup: bool = False,
    include_retirement: bool = False,
) -> dict[str, Any] | None:
    """Read one consistent PostgreSQL project snapshot in the U1 contract shape.

    Payloads are returned as parsed JSON (not JSONB text) so source and target
    content digests compare structurally, independent of JSONB key ordering.
    """
    from psycopg.rows import dict_row

    project_id = str(project_id)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT algorithm_revision FROM w5_algorithm.store_revision WHERE project_id=%s",
            (project_id,),
        )
        meta = cursor.fetchone()
        if meta is None:
            return None
        revision = int(meta["algorithm_revision"])
        cursor.execute(
            f"SELECT {SNAPSHOT_ALGORITHM_COLUMNS} FROM w5_algorithm.algorithm "
            "WHERE project_id=%s ORDER BY project_id, id",
            (project_id,),
        )
        algorithms = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            f"SELECT {_qualified_columns(VERSION_COLUMNS, 'versions.')} "
            "FROM w5_algorithm.algorithm_version AS versions "
            "WHERE versions.project_id=%s ORDER BY versions.algorithm_id, versions.id",
            (project_id,),
        )
        versions = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            f"SELECT {_qualified_columns(ANALYSIS_COLUMNS, 'analyses.')} "
            "FROM w5_algorithm.algorithm_external_analysis AS analyses "
            "WHERE analyses.project_id=%s "
            "ORDER BY analyses.algorithm_id, analyses.external_analysis_id",
            (project_id,),
        )
        analyses = [dict(row) for row in cursor.fetchall()]
        cleanup: list[dict] = []
        cleanup_capability = None
        if include_cleanup:
            cursor.execute(
                "SELECT to_regclass(%s) AS present",
                ("w5_algorithm.external_algorithm_cleanup",),
            )
            present = cursor.fetchone()["present"] is not None
            cleanup_capability = "PRESENT" if present else "ABSENT"
            if present:
                cursor.execute(
                    "SELECT project_id,operation_id,algorithm_id,product_id,generation,"
                    "state,payload::text AS payload_json,created_at::text AS created_at,"
                    "updated_at::text AS updated_at "
                    "FROM w5_algorithm.external_algorithm_cleanup "
                    "WHERE project_id=%s ORDER BY created_at, operation_id",
                    (project_id,),
                )
                cleanup = [dict(row) for row in cursor.fetchall()]
        retirement: dict[str, list[dict]] = {}
        retirement_capability = None
        if include_retirement:
            required = (
                "version_retirements", "mutation_reservations",
                "version_retirement_tombstones",
            )
            cursor.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = %s AND table_name = ANY(%s)",
                ("w5_algorithm", list(required)),
            )
            present = {str(row["table_name"]) for row in cursor.fetchall()}
            retirement_capability = (
                "PRESENT" if set(required) <= present else "ABSENT"
            )
            if retirement_capability == "PRESENT":
                cursor.execute(
                    "SELECT operation_id,project_id,algorithm_id,action,"
                    "retirement_version_id,target_version_id,"
                    "expected_current_version_id,expected_algorithm_revision,"
                    "request_fingerprint,operator,stage,gate_state,fence_token,"
                    "lease_owner,lease_expires_at::text AS lease_expires_at,"
                    "plan::text AS plan_json,remote_receipts::text AS remote_receipts_json,"
                    "last_error,created_at::text AS created_at,"
                    "updated_at::text AS updated_at "
                    "FROM w5_algorithm.version_retirements WHERE project_id=%s "
                    "ORDER BY operation_id",
                    (project_id,),
                )
                retirement["retirement_operations"] = [
                    dict(row) for row in cursor.fetchall()
                ]
                cursor.execute(
                    "SELECT reservation_id,project_id,algorithm_id,writer,kind,owner,"
                    "state,steps::text AS steps_json,"
                    "evidence::text AS evidence_json,"
                    "expires_at::text AS expires_at,created_at::text AS created_at,"
                    "updated_at::text AS updated_at "
                    "FROM w5_algorithm.mutation_reservations WHERE project_id=%s "
                    "ORDER BY reservation_id",
                    (project_id,),
                )
                retirement["retirement_reservations"] = [
                    dict(row) for row in cursor.fetchall()
                ]
                cursor.execute(
                    "SELECT project_id,algorithm_id,version_id,state,"
                    "external_algo_version_id,operation_id,"
                    "created_at::text AS created_at,updated_at::text AS updated_at "
                    "FROM w5_algorithm.version_retirement_tombstones"
                    " WHERE project_id=%s ORDER BY algorithm_id, version_id",
                    (project_id,),
                )
                retirement["retirement_tombstones"] = [
                    dict(row) for row in cursor.fetchall()
                ]
    for row in algorithms:
        row["payload_json"] = _decode_json(row["payload_json"], expect=dict)
    for row in versions:
        row["payload_json"] = _decode_json(row["payload_json"], expect=dict)
    for row in analyses:
        row["payload_json"] = _decode_json(row["payload_json"], expect=dict)
        row["compute_platform_ids_json"] = _decode_json(
            row["compute_platform_ids_json"], expect=list
        )
    tables = {"algorithms": algorithms, "versions": versions, "analyses": analyses}
    if include_cleanup:
        tables["cleanup"] = cleanup
    if include_retirement:
        tables.update(retirement)
    body = _snapshot_body(
        project_id, revision, tables,
        contract_version=(
            CONTRACT_VERSION_V3 if include_retirement
            else CONTRACT_VERSION_V2 if include_cleanup
            else CONTRACT_VERSION
        ),
        schema_version=(
            SCHEMA_VERSION_V3 if include_retirement
            else SCHEMA_VERSION_V2 if include_cleanup
            else SCHEMA_VERSION
        ),
        cleanup_capability=cleanup_capability,
        retirement_capability=retirement_capability,
    )
    body["snapshot_digest"] = _digest(body)
    from datetime import datetime, timezone

    body["captured_at"] = datetime.now(timezone.utc).isoformat()
    return body
