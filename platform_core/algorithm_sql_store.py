from __future__ import annotations

import decimal
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Mapping, Sequence

from filelock import FileLock

from .algorithm_retirement_bridge import validate_retirement_replacement
from .errors import PlatformError
from .performance_diagnostics import connect_sqlite


SCHEMA_VERSION = 5
DB_FILENAME = "algorithms.sqlite3"
BACKUP_FILENAME = "algorithms.json.pre-sql-migration-backup"
#: Ledger of confirmed external-product deletions plus the durable outbox
#: receipt. It shares a transaction with the algorithm retirement flags, so it
#: is part of this store's schema and never a second cleanup system.
CLEANUP_SCHEMA = """CREATE TABLE IF NOT EXISTS external_algorithm_cleanup (
    operation_id TEXT PRIMARY KEY, algorithm_id TEXT NOT NULL, product_id TEXT NOT NULL,
    state TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
); CREATE UNIQUE INDEX IF NOT EXISTS external_algorithm_cleanup_identity
ON external_algorithm_cleanup(algorithm_id,product_id) WHERE state<>'CLEANUP_COMPLETED';"""
_INIT_LOCK_TIMEOUT = 30


def _ddl_statements(script: str) -> tuple[str, ...]:
    """Split one DDL script into the statements that must run transactionally.

    The scripts here contain no semicolons inside literals, so a split on ``;`` is
    the exact statement list. It exists because ``executescript`` implicitly
    commits any open transaction, which defeats an all-or-nothing schema upgrade.
    """
    return tuple(part.strip() for part in script.split(";") if part.strip())


def _canonical_record(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _business_change(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    *,
    ignored: tuple[str, ...] = ("updated_at",),
) -> bool:
    """Whether a write changed business content (never a timestamp-only touch)."""
    if before is None or after is None:
        return before is not after

    def comparable(value: Mapping[str, Any]) -> dict[str, Any]:
        return {key: item for key, item in value.items() if key not in ignored}

    return _canonical_record(comparable(before)) != _canonical_record(comparable(after))


_LEGACY_REMOTE_VERSION_FIELDS = frozenset({
    "external_algo_version_id",
    "external_publish_status",
})
#: Metric candidate priority for the algorithm-library card (first legal wins).
_LIBRARY_METRIC_PATHS = (
    ("map50",),
    ("mAP50",),
    ("metrics", "map50"),
    ("metrics", "mAP50"),
    ("metrics", "metrics/mAP50(B)"),
    ("evaluation", "metrics", "map50"),
    ("evaluation", "metrics", "mAP50"),
    ("evaluation", "metrics", "metrics/mAP50(B)"),
)
class AlgorithmSqlStore:
    """SQL-backed algorithm asset store with lossless JSON migration.

    Public callers keep using the legacy algorithm object shape. Internally the
    algorithm, version and external-analysis records live in relational tables.
    Unknown/future fields are retained in payload_json so migrations remain
    forward compatible.
    """

    def __init__(self, json_path: Path, *, initialization_guard=None):
        self.json_path = Path(json_path)
        self.project_dir = self.json_path.parent
        self.db_path = self.project_dir / DB_FILENAME
        self.backup_path = self.project_dir / BACKUP_FILENAME
        self.project_id = self.project_dir.name
        self.project_dir.mkdir(parents=True, exist_ok=True)
        # The repository that owns write authority for this project installs a
        # guard here, so WAL transition, schema bootstrap, legacy import and the
        # legacy backup are performed *by the admitted writer only* - not by a
        # stale SQLite reader that happens to call ``read_all`` after a cutover.
        self._initialization_guard = initialization_guard

    def _connect(self) -> sqlite3.Connection:
        conn = connect_sqlite(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        # Ordinary connections never negotiate persistent journal state. Set
        # the wait policy first so concurrent writers rely on SQLite's own
        # busy handling instead of racing during connection initialization.
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _initialization_complete(self, conn: sqlite3.Connection) -> bool:
        try:
            meta = {
                str(row[0]): str(row[1])
                for row in conn.execute(
                    "SELECT key,value FROM algorithm_store_meta "
                    "WHERE key IN ('schema_version','legacy_json_migrated')"
                ).fetchall()
            }
        except sqlite3.OperationalError as error:
            if "no such table" in str(error).lower():
                return False
            raise
        version = str(meta.get("schema_version") or "")
        if version.isdigit() and int(version) > SCHEMA_VERSION:
            raise PlatformError(
                "ALGORITHM_STORE_SCHEMA_NEWER_THAN_BUILD",
                "算法库 schema 版本高于当前构建，已拒绝读写",
                f"database={version} build={SCHEMA_VERSION}",
                "请升级本平台后再操作；不支持降级或静默忽略。",
                409,
            )
        if version != str(SCHEMA_VERSION) or meta.get("legacy_json_migrated") != "1":
            return False
        # A version string is a claim; the structures are the fact. A schema-4
        # database written before the retirement domain existed still carried
        # "schema 4", so readiness must prove the tables, indexes and the
        # per-algorithm revision column really exist.
        return not self._missing_structures(conn)

    #: Structures that must exist before a store may be called ready.
    READY_TABLES = (
        "algorithm_store_meta", "algorithms", "algorithm_versions",
        "algorithm_external_analyses", "retirement_meta", "version_retirements",
        "mutation_reservations", "version_retirement_tombstones",
    )
    READY_INDEXES = (
        "ux_retirement_active_algorithm", "ix_reservation_scope",
        "ix_retirement_tombstone_version",
    )

    def _missing_structures(self, conn: sqlite3.Connection) -> list[str]:
        try:
            names = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table','index')"
                ).fetchall()
            }
        except sqlite3.OperationalError:
            return ["<schema unreadable>"]
        missing = [name for name in self.READY_TABLES if name not in names]
        missing.extend(
            f"index:{name}" for name in self.READY_INDEXES if name not in names
        )
        if "algorithms" in names:
            try:
                columns = {
                    str(row[1])
                    for row in conn.execute("PRAGMA table_info(algorithms)").fetchall()
                }
            except sqlite3.OperationalError:
                columns = set()
            if "algorithm_revision" not in columns:
                missing.append("algorithms.algorithm_revision")
        return missing

    def _ready_without_init_lock(self) -> bool:
        """Return ready-state using a short, read-only probe.

        A fully initialized database is the common case. Avoid taking the
        cross-process init FileLock on every CRUD call; if the probe cannot
        prove readiness quickly, fall back to the locked initialization path.
        """
        if not self.db_path.is_file():
            return False
        try:
            with closing(
                sqlite3.connect(self.db_path, timeout=0.25, isolation_level=None)
            ) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA busy_timeout=250")
                mode = str(
                    conn.execute("PRAGMA journal_mode").fetchone()[0]
                ).lower()
                return mode == "wal" and self._initialization_complete(conn)
        except sqlite3.Error:
            return False

    # -- local cutover authority barrier -----------------------------------
    # Persistent, project-level evidence that this SQLite copy is no longer the
    # admitted writer. It is written into the SQLite metadata *before* PostgreSQL
    # commits the switch and is only relaxed by a fully verified rollback, so a
    # lost local admission record cannot silently re-open SQLite for writing.
    BARRIER_KEY = "cutover_authority_barrier"

    def write_authority_barrier(self, record: Mapping[str, Any]) -> bool:
        """Persist the barrier inside the store; never creates a new catalog."""
        if not self._ready_without_init_lock():
            return False
        payload = json.dumps(dict(record), ensure_ascii=False, sort_keys=True)
        with closing(self._connect()) as conn:
            with conn:
                self._set_meta(conn, self.BARRIER_KEY, payload)
        return True

    def read_authority_barrier(self) -> dict | None:
        return self.read_authority_barrier_file(self.db_path)

    @classmethod
    def read_authority_barrier_file(cls, db_path: str | Path) -> dict | None:
        """Read the barrier from one SQLite file without initializing it.

        A normal (not read-only URI) connection is used on purpose: a WAL
        database with no live ``-shm`` cannot always be opened read-only, and a
        healthy catalog must never look "damaged" just because nobody else has
        it open yet.
        """
        path = Path(db_path)
        if not path.is_file():
            return None
        try:
            with closing(connect_sqlite(path, timeout=1.0)) as conn:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                    ("algorithm_store_meta",),
                ).fetchone()
                if rows is None:
                    return None
                row = conn.execute(
                    "SELECT value FROM algorithm_store_meta WHERE key=?",
                    (cls.BARRIER_KEY,),
                ).fetchone()
        except sqlite3.Error as error:
            raise PlatformError(
                "ALGORITHM_CUTOVER_BARRIER_UNREADABLE",
                "算法存储的切换栅栏无法读取，已拒绝写入",
                str(error),
                "请核验本地算法库与准入记录后再重试。",
                409,
            ) from error
        if row is None:
            return None
        try:
            value = json.loads(str(row[0]))
        except ValueError as error:
            raise PlatformError(
                "ALGORITHM_CUTOVER_BARRIER_INVALID",
                "算法存储的切换栅栏内容损坏，已拒绝写入",
                str(error),
                "请从权威状态重建栅栏后再重试。",
                409,
            ) from error
        if not isinstance(value, dict):
            raise PlatformError(
                "ALGORITHM_CUTOVER_BARRIER_INVALID",
                "算法存储的切换栅栏内容损坏，已拒绝写入",
                "barrier must be an object",
                "请从权威状态重建栅栏后再重试。",
                409,
            )
        return value

    def ensure_ready(self) -> None:
        # The steady-state path is read-only and lock-free across processes.
        # Only an uninitialized/uncertain store enters the persistent init lock.
        if self._ready_without_init_lock():
            return
        guard = self._initialization_guard
        if guard is None:
            self._initialize_persistent_state()
            return
        # Persistent initialization is a real write: it must run inside the
        # caller's write-authority guard (one project, one writer), never
        # beside it. The guard is not re-entered below, and the init body only
        # touches this store, so there is no cycle back into ``ensure_ready``.
        with guard():
            self._initialize_persistent_state()

    def _initialize_persistent_state(self) -> None:
        # WAL transition, schema bootstrap and legacy migration are persistent
        # database initialization. Keep them under one store-owned cross-process
        # lock; normal CRUD transactions remain independently concurrent.
        lock = FileLock(
            str(self.db_path.resolve()) + ".init.lock",
            timeout=_INIT_LOCK_TIMEOUT,
        )
        with lock:
            with closing(self._connect()) as conn:
                try:
                    mode = str(
                        conn.execute("PRAGMA journal_mode").fetchone()[0]
                    ).lower()
                    if mode == "wal" and self._initialization_complete(conn):
                        return
                    if mode != "wal":
                        mode = str(
                            conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                        ).lower()
                    if mode != "wal":
                        raise RuntimeError(
                            f"algorithm store requires WAL mode, got {mode}"
                        )

                    # One explicit transaction owns every structural change and
                    # the readiness marker. ``executescript`` is deliberately not
                    # used: it commits whatever is pending, which is how a failed
                    # upgrade could leave a database announcing schema N while
                    # missing the structures the marker promised.
                    self._begin_initialization(conn)
                    try:
                        self._ensure_schema(conn)
                        from datetime import datetime, timezone

                        from .algorithm_retirement_bridge import ensure_authority_schema

                        # A5: retirement tables and the per-algorithm revision
                        # column live in this same database.
                        ensure_authority_schema(
                            conn,
                            now=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                        )
                        migrated = self._meta(conn, "legacy_json_migrated") == "1"
                        count = int(
                            conn.execute("SELECT COUNT(*) FROM algorithms").fetchone()[0]
                        )
                        if not migrated and count == 0 and self.json_path.exists():
                            legacy = self._read_legacy_json()
                            self._backup_legacy_json()
                            self._replace_all(
                                conn,
                                legacy,
                                allow_legacy_remote_fields=True,
                            )
                            self._set_meta(conn, "legacy_json_migrated", "1")
                            self._set_meta(
                                conn,
                                "legacy_json_sha256",
                                self._sha256_file(self.json_path),
                            )
                        elif not migrated:
                            self._set_meta(conn, "legacy_json_migrated", "1")
                        # Prove the structures before claiming the version. A
                        # failure here rolls the whole initialization back, so a
                        # restart re-runs it instead of trusting a false marker.
                        missing = self._missing_structures(conn)
                        if missing:
                            raise PlatformError(
                                "ALGORITHM_STORE_SCHEMA_INCOMPLETE",
                                "算法库 schema 结构不完整，升级未完成",
                                ",".join(missing),
                                "请重新启动服务以完成数据库升级；未完成前不允许算法写入。",
                                409,
                            )
                        self._set_meta(conn, "schema_version", str(SCHEMA_VERSION))
                        conn.commit()
                    except BaseException:
                        if conn.in_transaction:
                            conn.rollback()
                        raise
                except Exception:
                    if conn.in_transaction:
                        conn.rollback()
                    raise

    @staticmethod
    def _begin_initialization(conn: sqlite3.Connection) -> None:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")

    def has_verified_training_version_readonly(self, task_id: str, snapshot_id: str, models) -> bool:
        """Attest an already initialized version without migrating legacy data."""
        return bool(self.verified_training_version_identity_readonly(task_id, snapshot_id, models))

    @staticmethod
    def _model_contract(models):
        return {(str(item.get("ref") or ""), str(item.get("sha256") or ""),
                 item.get("size_bytes")) for item in models if isinstance(item, Mapping)}

    def _verified_training_version_ids(self, conn, task_id, snapshot_id, models):
        if not self._initialization_complete(conn):
            return ()
        rows = conn.execute(
            """SELECT versions.* FROM algorithm_versions AS versions
               JOIN algorithms ON algorithms.id=versions.algorithm_id
               WHERE algorithms.project_id=? AND versions.training_job_id=?
               AND versions.artifact_verified=1
               AND versions.training_status IN ('SUCCEEDED','PARTIAL_SUCCESS')""",
            (self.project_id, str(task_id)),
        ).fetchall()
        expected = self._model_contract(models)
        matched = []
        for row in rows:
            version = self._version_from_row(row)
            committed = self._model_contract(version.get("verified_models", []))
            if expected and version.get("snapshot_id") == snapshot_id and committed == expected:
                matched.append(str(row["id"]))
        return tuple(sorted(matched))

    def verified_training_version_identity_readonly(self, task_id: str, snapshot_id: str, models):
        """Return only this task's verified version IDs, never project WAL metadata."""
        if not self.db_path.is_file():
            return ()
        try:
            with closing(sqlite3.connect(self.db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                return self._verified_training_version_ids(conn, task_id, snapshot_id, models)
        except sqlite3.Error:
            return ()

    @contextmanager
    def verified_training_version_guard(self, task_id, snapshot_id, models, expected_ids):
        """Fence a short final detach against concurrent version writes.

        The task DB guard must be acquired first. This second DB write gate is
        intentionally held only across the final check and atomic rename; the
        long archive and model hashing happen before either write gate.
        """
        if not self.db_path.is_file() or not expected_ids:
            raise RuntimeError("MODEL_VERSION_CHANGED")
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA busy_timeout=500")
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._verified_training_version_ids(conn, task_id, snapshot_id, models) != tuple(expected_ids):
                    raise RuntimeError("MODEL_VERSION_CHANGED")
                yield
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def bootstrap_summary(self, limit=500):
        """Bounded basic columns, never hydrate version/report payloads at boot."""
        self.ensure_ready()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            revision = int(self._meta(conn, "algorithm_revision") or 0)
            total = conn.execute("SELECT COUNT(*) FROM algorithms WHERE project_id=?", (self.project_id,)).fetchone()[0]
            rows = conn.execute("SELECT id,name,remark,industry,algorithm_type,current_version_id,created_at,updated_at,source_type,master_data_readonly FROM algorithms WHERE project_id=? ORDER BY sort_index,created_at DESC,id LIMIT ?", (self.project_id,max(1,min(500,int(limit))))).fetchall()
            conn.commit()
        return [dict(row, versions=[], versions_deferred=True) for row in rows], total, revision

    def asset_algorithms(self, *, page=1, page_size=20, query='', algorithm_type='', industry='', source_type='', status='', sort='updated'):
        from .model_asset_views import text
        self._asset_page(page,page_size)
        sorts={'updated':'a.updated_at DESC,a.id','created':'a.created_at DESC,a.id','name':'a.name,a.id','name_desc':'a.name DESC,a.id'}
        if sort not in sorts:raise PlatformError('ASSET_INVALID_QUERY','排序参数非法','',status_code=422)
        self.ensure_ready()
        condition=['a.project_id=?'];args=[self.project_id]
        if query.strip():condition.append('instr(lower(a.name),lower(?))>0');args.append(query.strip()[:120])
        expressions={'algorithm_type':'a.algorithm_type','industry':'a.industry','source_type':'a.source_type','status':"json_extract(a.payload_json,'$.status')"}
        for key,value in [('algorithm_type',algorithm_type),('industry',industry),('source_type',source_type),('status',status)]:
            if value:condition.append(expressions[key]+'=?');args.append(value)
        where=' AND '.join(condition)
        with closing(self._connect()) as conn:
            conn.execute('BEGIN')
            revision=int(self._meta(conn,'algorithm_revision') or 0)
            total=conn.execute('SELECT COUNT(*) FROM algorithms a WHERE '+where,args).fetchone()[0]
            rows=conn.execute("SELECT a.id,a.name,a.algorithm_type,a.industry,a.source_type,a.current_version_id,a.created_at,a.updated_at,json_extract(a.payload_json,'$.status') AS status,(SELECT COUNT(*) FROM algorithm_versions v WHERE v.algorithm_id=a.id) AS version_count,(SELECT version_name FROM algorithm_versions v WHERE v.algorithm_id=a.id AND v.id=a.current_version_id) AS current_version_name FROM algorithms a WHERE "+where+' ORDER BY '+sorts[sort]+' LIMIT ? OFFSET ?',args+[page_size,(page-1)*page_size]).fetchall()
            options={key:[text(row[0]) for row in conn.execute('SELECT DISTINCT '+expression+' FROM algorithms a WHERE a.project_id=? AND '+expression+" IS NOT NULL AND "+expression+"<>'' ORDER BY 1 LIMIT 100",(self.project_id,)).fetchall()] for key,expression in expressions.items()}
            conn.commit()
        return {'project_id':self.project_id,'items':[{**{key:text(value) for key,value in dict(row).items()},'versions_deferred':True,'current_version':{'id':row['current_version_id'],'version_name':text(row['current_version_name'])} if row['current_version_id'] else None} for row in rows],'total':total,'page':page,'page_size':page_size,'algorithm_revision':revision,'filter_options':options}

    def library_algorithms(self, *, statistics, master_digest='', categories=(), page=1, page_size=10,
                           query='', algorithm_type='', industry='', source_type='', training_state='', category_ids='', sort='comprehensive'):
        """Opt-in library semantics; SQL filters/sorts the whole project before LIMIT.

        Statistics are a per-request projection of the existing training owner,
        never stored here. Version/report payloads are not hydrated for cards.
        """
        import math
        self._asset_page(page, page_size)
        sorts={'comprehensive':'(training_status IS NOT NULL) DESC,sort_index,created_at DESC,id',
               'updated':"COALESCE(NULLIF(updated_at,''),created_at) DESC,sort_index,id",
               'training':'successful_training_count DESC,sort_index,id','metric':'map50_percent DESC,sort_index,id',
               'created':'created_at DESC,id','name':'name,id','name_desc':'name DESC,id'}
        if sort not in sorts or training_state not in ('','all','trainable','training','trained','untrained','blocked') or source_type not in ('','all','internal','external'):
            raise PlatformError('ASSET_INVALID_QUERY','算法库查询参数非法','',status_code=422)
        def metric(raw):
            """First legal metric candidate, in the documented priority order.

            The payload is parsed here (not pre-flattened with json_extract) so a
            JSON ``true`` cannot arrive as an integer, a string is parsed as a
            decimal to keep extreme magnitudes exact, and only a value whose
            *scaled* magnitude is representable as a finite double wins - the same
            rule the PostgreSQL projection applies.
            """
            try:payload=json.loads(raw) if raw else {}
            except (TypeError,ValueError):return None
            if not isinstance(payload,dict):return None
            for path in _LIBRARY_METRIC_PATHS:
                value=payload
                for key in path:
                    value=value.get(key) if isinstance(value,dict) else None
                if value is None or isinstance(value,bool):continue
                if isinstance(value,str):
                    text=value.strip()
                    if not text:continue
                    try:exact=decimal.Decimal(text)
                    except (decimal.InvalidOperation,ValueError):continue
                    if not exact.is_finite():continue
                    scaled=exact if exact>1 else exact*100
                    if scaled!=0 and not (decimal.Decimal('1e-300')<=abs(scaled)<=decimal.Decimal('1e308')):continue
                    try:number=float(scaled)
                    except (OverflowError,ValueError):continue
                    if math.isfinite(number):return number
                    continue
                if not isinstance(value,(int,float)):continue
                number=float(value)
                if not math.isfinite(number):continue
                scaled=number if number>1 else number*100
                if scaled==0 or 1e-300<=abs(scaled)<=1e308:
                    return scaled
            return None
        self.ensure_ready()
        external="upper(COALESCE(a.source_type,''))='EXTERNAL'"
        ready=f"CASE WHEN NOT ({external}) THEN a.algorithm_type IN ('yolo_ultralytics','paddle_detection') WHEN upper(COALESCE(a.provider_type,''))<>'CHANG_LIAN' THEN 1 WHEN a.external_active=0 THEN 0 WHEN NOT EXISTS (SELECT 1 FROM algorithm_external_analyses x WHERE x.algorithm_id=a.id AND x.analysis_type='1' AND CAST(json_extract(x.payload_json,'$.status') AS TEXT)='1') THEN 0 WHEN ?='' OR COALESCE(json_extract(a.payload_json,'$.external_master_data_digest'),'')<>? THEN 0 ELSE 1 END"
        cte=f"""WITH stats AS (SELECT json_extract(value,'$.algorithm_id') AS algorithm_id,
                   json_extract(value,'$.count') AS count,json_extract(value,'$.active') AS active,
                   json_extract(value,'$.filter_active') AS filter_active FROM json_each(?)),
          cards AS (SELECT a.id,a.name,a.remark,a.industry,a.algorithm_type,a.source_type,a.provider_type,
            a.external_category_id,a.external_product_id,a.external_active,a.current_version_id,a.created_at,a.updated_at,a.sort_index,
            json_extract(a.payload_json,'$.source_name') AS source_name,
            json_extract(a.payload_json,'$.external_deletion_status') AS external_status,
            {ready} AS trainable,COALESCE(stats.count,0) AS successful_training_count,
            stats.active AS training_status,COALESCE(stats.filter_active,0) AS filter_active,
            (SELECT COUNT(*) FROM algorithm_versions n WHERE n.algorithm_id=a.id) AS version_count,
            v.id AS current_record_id,v.version_name AS current_version_name,
            (SELECT lv.id FROM algorithm_versions lv WHERE lv.algorithm_id=a.id ORDER BY lv.created_at DESC,lv.sort_index,lv.id LIMIT 1) AS latest_created_version_id,
            (SELECT lv.version_name FROM algorithm_versions lv WHERE lv.algorithm_id=a.id ORDER BY lv.created_at DESC,lv.sort_index,lv.id LIMIT 1) AS latest_created_version_name,
            library_map50(v.payload_json) AS map50_percent
          FROM algorithms a LEFT JOIN algorithm_versions v ON v.algorithm_id=a.id AND v.id=a.current_version_id
          LEFT JOIN stats ON stats.algorithm_id=a.id WHERE a.project_id=?) """
        args=[self._dumps(statistics),str(master_digest),str(master_digest),self.project_id]
        conditions=['1=1']
        if query.strip():conditions.append('(instr(lower(name),lower(?))>0 OR instr(lower(id),lower(?))>0)');args.extend([query.strip()]*2)
        for field,value in [('algorithm_type',algorithm_type),('industry',industry)]:
            if value:conditions.append(field+'=?');args.append(value)
        if source_type in ('internal','external'):conditions.append("upper(COALESCE(source_type,''))"+('=' if source_type=='external' else '<>')+"'EXTERNAL'")
        selected=[v for v in category_ids.split(',') if v]
        if len(selected)>100:raise PlatformError('ASSET_INVALID_QUERY','品目选择超限','',status_code=422)
        if selected:
            # The Vue selector accepts leaves only; matching retains official ancestor identity.
            parents={str(c.get('id',c.get('categoryId',''))):str(c.get('parentId') or '') for c in categories}
            matched=set(selected)
            for category in parents:
                ancestor=category;seen=set()
                while ancestor and ancestor not in seen:
                    if ancestor in selected:matched.add(category);break
                    seen.add(ancestor);ancestor=parents.get(ancestor,'')
            conditions.append('external_category_id IN (SELECT value FROM json_each(?))');args.append(self._dumps(sorted(matched)))
        conditions.extend({'trainable':['trainable=1'],'blocked':['trainable=0'],'training':['filter_active=1'],
                           'trained':['version_count>0'],'untrained':['version_count=0']}.get(training_state,[]))
        where=' WHERE '+' AND '.join(conditions)
        with closing(self._connect()) as conn:
            conn.create_function('library_map50',1,metric,deterministic=True)
            conn.execute('BEGIN')
            total=conn.execute(cte+'SELECT COUNT(*) FROM cards'+where,args).fetchone()[0]
            rows=conn.execute(cte+'SELECT * FROM cards'+where+' ORDER BY '+sorts[sort]+' LIMIT ? OFFSET ?',args+[page_size,(page-1)*page_size]).fetchall()
            options={key:[r[0] for r in conn.execute('SELECT DISTINCT '+key+" FROM algorithms WHERE project_id=? AND "+key+"<>'' ORDER BY 1",(self.project_id,))] for key in ('industry','algorithm_type')}
            revision=int(self._meta(conn,'algorithm_revision') or 0);conn.commit()
        items=[]
        for row in rows:
            item=dict(row);item.pop('sort_index');item.pop('filter_active');item['trainable']=bool(item['trainable']);item['external_active']=None if item['external_active'] is None else bool(item['external_active'])
            item['trainability_message']='' if item['trainable'] else ('外部主数据下架、视觉分析缺失或同步版本过期，请到平台对接核对' if str(item['source_type']).upper()=='EXTERNAL' else '当前算法类型暂不支持直接训练')
            item['current_version']={'id':item['current_version_id'],'version_name':item.pop('current_version_name')} if item.pop('current_record_id') is not None else None
            latest_id=item.pop('latest_created_version_id',None);latest_name=item.pop('latest_created_version_name',None)
            item['latest_created_version']={'id':str(latest_id),'version_name':str(latest_name or '')} if latest_id else None
            item.pop('current_version_name',None);item['versions_deferred']=True;items.append(item)
        return {'project_id':self.project_id,'items':items,'total':total,'page':page,'page_size':page_size,
                'algorithm_revision':revision,'filter_options':options,
                'categories':[{'id':str(c.get('categoryId',c.get('id',''))),'name':str(c.get('categoryName',c.get('name',''))),'parentId':str(c.get('parentId') or '')} for c in categories]}

    @staticmethod
    def _asset_page(page,page_size):
        if type(page) is not int or page<1 or type(page_size) is not int or not 1<=page_size<=50:raise PlatformError('ASSET_INVALID_QUERY','分页范围非法','',status_code=422)

    def asset_algorithm_basic(self, algorithm_id):
        from .model_asset_views import text
        self.ensure_ready()
        with closing(self._connect()) as conn:
            row=conn.execute("SELECT id,name,remark,industry,algorithm_type,source_type,current_version_id,created_at,updated_at,provider_type,external_product_id,external_product_code,external_category_id,external_analysis_id,external_active,external_last_synced_at,json_extract(payload_json,'$.external_master_data_digest') AS external_master_data_digest,json_extract(payload_json,'$.master_data_readonly') AS master_data_readonly FROM algorithms WHERE project_id=? AND id=?",(self.project_id,str(algorithm_id))).fetchone()
        if row is None:raise PlatformError('ALGORITHM_NOT_FOUND','算法不存在','',status_code=404)
        result={key:text(value) for key,value in dict(row).items()}
        # The authorized editor must receive faithful business text. A display
        # sanitizer must never become the value written back on a name edit.
        clipped=[]
        for key in ('name','remark','industry','algorithm_type'):
            value=str(row[key] or '')
            result[key]=value[:16384]
            if len(value)>16384:clipped.append(key)
        # Same external-master predicate as the existing write owner; never grants authorization.
        result['editable']=not (str(row['source_type'] or '').upper()=='EXTERNAL' and row['master_data_readonly']==1)
        # Do not let a name-only edit overwrite redacted original text.
        result['deferred_fields']=clipped
        if clipped:result['editable']=False
        return result

    def asset_versions(self, algorithm_id, *, page=1, page_size=20):
        from .model_asset_views import version_columns,version_record,text
        self._asset_page(page,page_size);self.ensure_ready()
        with closing(self._connect()) as conn:
            conn.execute('BEGIN')
            row=conn.execute('SELECT id,name,current_version_id,algorithm_type,source_type,provider_type FROM algorithms WHERE project_id=? AND id=?',(self.project_id,str(algorithm_id))).fetchone()
            if row is None:raise PlatformError('ALGORITHM_NOT_FOUND','算法不存在','',status_code=404)
            total=conn.execute('SELECT COUNT(*) FROM algorithm_versions WHERE algorithm_id=?',(str(algorithm_id),)).fetchone()[0]
            rows=conn.execute('SELECT '+version_columns()+' FROM algorithm_versions v WHERE v.algorithm_id=? ORDER BY v.created_at DESC,v.sort_index,v.id LIMIT ? OFFSET ?',(str(algorithm_id),page_size,(page-1)*page_size)).fetchall()
            # Newest created identity is a whole-algorithm fact; one bounded row
            # keeps it independent from the requested page and stable on ties.
            latest=conn.execute('SELECT id,version_name FROM algorithm_versions WHERE algorithm_id=? ORDER BY created_at DESC,sort_index,id LIMIT 1',(str(algorithm_id),)).fetchone()
            numbers=conn.execute('SELECT id,version_no FROM algorithm_versions WHERE algorithm_id=?',(str(algorithm_id),)).fetchall()
            revision=int(self._meta(conn,'algorithm_revision') or 0);conn.commit()
        from .algorithm_retirement_bridge import authoritative_previous_version_id
        algorithm_payload={key:text(value) for key,value in dict(row).items()}
        try:
            algorithm_payload['rollback_target_version_id']=authoritative_previous_version_id(
                [{'id':text(item['id']),'version_no':text(item['version_no'])} for item in numbers],
                text(row['current_version_id']),
            ) if text(row['current_version_id']) else ''
        except PlatformError:
            algorithm_payload['rollback_target_version_id']=''
        return {'project_id':self.project_id,'algorithm':algorithm_payload,'items':[version_record(row,self._json_object) for row in rows],'total':total,'page':page,'page_size':page_size,'algorithm_revision':revision,'versions_deferred':False,
                'latest_created_version':({'id':text(latest['id']),'version_name':text(latest['version_name'])} if latest is not None else None)}

    def asset_version(self, algorithm_id, version_id, *, detail=True):
        from .model_asset_views import version_columns,version_record
        self.ensure_ready()
        with closing(self._connect()) as conn:
            row=conn.execute('SELECT '+version_columns(detail)+' FROM algorithm_versions v JOIN algorithms a ON a.id=v.algorithm_id WHERE a.project_id=? AND a.id=? AND v.id=?',(self.project_id,str(algorithm_id),str(version_id))).fetchone()
        if row is None:raise PlatformError('ALGORITHM_VERSION_NOT_FOUND','算法版本不存在或不属于当前算法','',status_code=404)
        return version_record(row,self._json_object)

    def read_all(self, *, summary_only: bool = False) -> list[dict]:
        self.ensure_ready()
        with self._connect() as conn:
            algorithm_rows = conn.execute(
                "SELECT * FROM algorithms WHERE project_id=? ORDER BY sort_index ASC, created_at DESC, id ASC",
                (self.project_id,),
            ).fetchall()
            if not algorithm_rows:
                return []

            # Prefetch child rows once for the project instead of issuing two
            # extra SELECTs per algorithm. This keeps the algorithm-list read
            # path O(1) in SQL round-trips as the catalog grows.
            # The algorithm card view must not deserialize archived Test samples
            # and label contracts (tens of MB per project) just to render names,
            # metrics and version actions. SQLite extracts the small contract
            # fields; full version evidence remains untouched for read_one().
            version_columns = "versions.*" if not summary_only else """
                versions.id, versions.algorithm_id, versions.version_name,
                versions.version_no, versions.training_job_id, versions.framework,
                versions.training_status, versions.stored_path, versions.model_name,
                versions.artifact_verified, versions.trainable,
                versions.external_analysis_id, versions.external_algo_version_id,
                versions.external_publish_status, versions.created_at,
                versions.finished_at, versions.sort_index,
                json_object(
                    'metrics', json_extract(versions.payload_json, '$.metrics'),
                    'map50', json_extract(versions.payload_json, '$.map50'),
                    'mAP50', json_extract(versions.payload_json, '$.mAP50'),
                    'training_lineage', json_extract(versions.payload_json, '$.training_lineage'),
                    'iteration_decision', json_extract(versions.payload_json, '$.iteration_decision'),
                    'confirmed_iteration_action', json_extract(versions.payload_json, '$.confirmed_iteration_action'),
                    'metric_credibility', json_extract(versions.payload_json, '$.metric_credibility'),
                    'evaluation', CASE WHEN json_type(versions.payload_json, '$.evaluation')='object'
                        THEN json_object(
                            'status', json_extract(versions.payload_json, '$.evaluation.status'),
                            'evaluation_id', json_extract(versions.payload_json, '$.evaluation.evaluation_id'),
                            'metrics', json_extract(versions.payload_json, '$.evaluation.metrics'))
                        ELSE NULL END
                ) AS payload_json
            """
            version_rows = conn.execute(
                f"""SELECT {version_columns}
                   FROM algorithm_versions AS versions
                   JOIN algorithms AS algorithms
                     ON algorithms.id=versions.algorithm_id
                   WHERE algorithms.project_id=?
                   ORDER BY versions.algorithm_id ASC,
                            versions.sort_index ASC,
                            versions.id ASC""",
                (self.project_id,),
            ).fetchall()
            analysis_rows = conn.execute(
                """SELECT analyses.*
                   FROM algorithm_external_analyses AS analyses
                   JOIN algorithms AS algorithms
                     ON algorithms.id=analyses.algorithm_id
                   WHERE algorithms.project_id=?
                   ORDER BY analyses.algorithm_id ASC,
                            analyses.sort_index ASC,
                            analyses.external_analysis_id ASC""",
                (self.project_id,),
            ).fetchall()
            versions_by_algorithm: dict[str, list[sqlite3.Row]] = {}
            for version_row in version_rows:
                versions_by_algorithm.setdefault(
                    str(version_row["algorithm_id"]), []
                ).append(version_row)
            analyses_by_algorithm: dict[str, list[sqlite3.Row]] = {}
            for analysis_row in analysis_rows:
                analyses_by_algorithm.setdefault(
                    str(analysis_row["algorithm_id"]), []
                ).append(analysis_row)

            result: list[dict] = []
            for row in algorithm_rows:
                algorithm_id = str(row["id"])
                item = self._json_object(row["payload_json"])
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
                self._overlay_optional(item, row, (
                    "source_type", "provider_type", "external_product_id", "external_product_code",
                    "external_category_id", "external_analysis_id", "external_active",
                    "master_data_readonly", "external_last_synced_at",
                ))
                if str(item.get("source_type") or "").upper() == "EXTERNAL":
                    item.setdefault("external_analysis_id", "")
                versions = versions_by_algorithm.get(algorithm_id, [])
                item["versions"] = [self._version_from_row(v) for v in versions]
                if summary_only:
                    item["versions_compact"] = True
                analyses = analyses_by_algorithm.get(algorithm_id, [])
                if analyses:
                    item["external_analyses"] = [self._analysis_from_row(a) for a in analyses]
                    item["external_analysis_ids"] = self._trainable_analysis_ids(item, analyses)
                elif str(item.get("source_type") or "").upper() == "EXTERNAL":
                    item.setdefault("external_analysis_ids", [])
                item.setdefault("version_operations", [])
                result.append(item)
            return result

    def replace_all(self, algorithms: Sequence[Mapping[str, Any]]) -> None:
        self.ensure_ready()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                preserved_legacy_remote_fields: dict[str, dict[str, Any]] = {}
                for row in conn.execute("SELECT * FROM algorithm_versions").fetchall():
                    current = self._version_from_row(row)
                    preserved_legacy_remote_fields[str(row["id"])] = {
                        field: current.get(field)
                        for field in _LEGACY_REMOTE_VERSION_FIELDS
                    }
                # D4: a bulk replacement must not reset an existing algorithm's
                # revision. Capture both the revision and the content so a
                # changed row still moves forward instead of silently keeping a
                # revision that no longer describes it.
                before = {
                    str(row["id"]): (
                        int(row["algorithm_revision"] or 0),
                        self._read_one_conn(conn, str(row["id"])),
                    )
                    for row in conn.execute(
                        "SELECT id, algorithm_revision FROM algorithms WHERE project_id=?",
                        (self.project_id,),
                    ).fetchall()
                }
                self._replace_all(
                    conn,
                    algorithms,
                    preserved_legacy_remote_fields=preserved_legacy_remote_fields,
                )
                self._restore_algorithm_revisions(conn, before)
                self._set_meta(conn, "schema_version", str(SCHEMA_VERSION))
                self._bump_revision(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _restore_algorithm_revisions(
        self,
        conn: sqlite3.Connection,
        before: Mapping[str, tuple[int, Mapping[str, Any] | None]],
    ) -> None:
        for algorithm_id, (revision, previous) in before.items():
            still_exists = conn.execute(
                "SELECT 1 FROM algorithms WHERE project_id=? AND id=?",
                (self.project_id, algorithm_id),
            ).fetchone()
            if still_exists is None:
                # The algorithm was removed by the replacement; its stable
                # identity is not reused, so there is no revision to keep.
                continue
            current = self._read_one_conn(conn, algorithm_id)
            moved = revision + (1 if _business_change(previous, current) else 0)
            conn.execute(
                "UPDATE algorithms SET algorithm_revision=? WHERE project_id=? AND id=?",
                (moved, self.project_id, algorithm_id),
            )

    def revision(self) -> int:
        """Return the durable algorithm graph revision for cache invalidation."""
        self.ensure_ready()
        with self._connect() as conn:
            try:
                return max(0, int(self._meta(conn, "algorithm_revision") or 0))
            except (TypeError, ValueError):
                return 0

    def algorithm_revision(self, algorithm_id: str) -> int:
        """D4: the per-algorithm revision a rollback plan must name."""
        self.ensure_ready()
        from .algorithm_retirement_bridge import algorithm_revision

        with closing(self._connect()) as conn:
            return algorithm_revision(conn, self.project_id, str(algorithm_id))

    def _bump_algorithm_revision(
        self, conn: sqlite3.Connection, algorithm_id: str,
    ) -> int:
        """Move one algorithm's revision inside the caller's transaction.

        Never called outside a write transaction: the revision must roll back
        together with the business change it describes.
        """
        from .algorithm_retirement_bridge import bump_algorithm_revision

        return bump_algorithm_revision(conn, self.project_id, str(algorithm_id))

    def read_one(self, algorithm_id: str) -> dict | None:
        self.ensure_ready()
        with closing(self._connect()) as conn:
            return self._read_one_conn(conn, str(algorithm_id))

    def conversion_source_version(self, algorithm_id: str, version_id: str):
        """Read the source contract for a single version without opening its siblings."""
        self.ensure_ready()
        with closing(self._connect()) as conn:
            row = conn.execute(
                """SELECT v.*, a.name AS algorithm_name, a.current_version_id
                   FROM algorithm_versions v JOIN algorithms a ON a.id=v.algorithm_id
                   WHERE a.project_id=? AND a.id=? AND v.id=?""",
                (self.project_id, algorithm_id, version_id),
            ).fetchone()
            if row is None:
                return None, None
            return {"id": row["algorithm_id"], "name": row["algorithm_name"],
                    "current_version_id": row["current_version_id"]}, self._version_from_row(row)

    def conversion_source_page(self, search: str, *, offset: int, limit: int):
        """Search metadata first, then hydrate only rows on the requested page."""
        self.ensure_ready()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """SELECT v.*, a.name AS algorithm_name, a.current_version_id
                   FROM algorithm_versions v JOIN algorithms a ON a.id=v.algorithm_id
                   WHERE a.project_id=? AND (
                       ?='' OR instr(lower(a.name || ' ' || a.id || ' ' ||
                           coalesce(v.version_name, '') || ' ' || v.id || ' ' ||
                           coalesce(v.model_name, '')), ?) > 0
                   )
                   ORDER BY a.sort_index, a.created_at DESC, a.id,
                            (v.id=a.current_version_id) DESC, v.sort_index, v.id
                   LIMIT ? OFFSET ?""",
                (self.project_id, search, search, limit, offset),
            ).fetchall()
            return [
                ({"id": row["algorithm_id"], "name": row["algorithm_name"],
                  "current_version_id": row["current_version_id"]}, self._version_from_row(row))
                for row in rows
            ]

    def training_display_refs(self, task_ids):
        """One bounded index query for visible tasks; no version/report hydration."""
        ids=list(dict.fromkeys(str(value) for value in task_ids))
        if not ids:return {}
        if len(ids)>100:raise ValueError('task reference page too large')
        self.ensure_ready()
        with closing(self._connect()) as conn:
            rows=conn.execute("SELECT v.training_job_id AS task_id,COUNT(*) AS reference_count,MIN(a.id) AS algorithm_id,MIN(a.name) AS algorithm_name,MIN(v.id) AS version_id FROM algorithm_versions v JOIN algorithms a ON a.id=v.algorithm_id WHERE a.project_id=? AND v.training_job_id IN ("+','.join('?' for _ in ids)+") GROUP BY v.training_job_id",[self.project_id,*ids]).fetchall()
        from .model_asset_views import text
        return {row['task_id']:{key:text(value) for key,value in dict(row).items()} for row in rows}

    def training_version_refs(self, task_id: str) -> list[tuple[str, str]]:
        """Find a training task's version owners without reading large JSON payloads.

        The existing training_job_id index is the authoritative fast path.
        Callers retain their legacy scan when an older record has no indexed
        task identity (for example, a lineage-only historical version).
        """
        self.ensure_ready()
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """SELECT versions.algorithm_id, versions.id
                   FROM algorithm_versions AS versions
                   JOIN algorithms ON algorithms.id=versions.algorithm_id
                   WHERE algorithms.project_id=? AND versions.training_job_id=?
                   ORDER BY versions.algorithm_id, versions.id""",
                (self.project_id, str(task_id)),
            ).fetchall()
        return [(str(row["algorithm_id"]), str(row["id"])) for row in rows]

    def exists(self, algorithm_id: str) -> bool:
        """Project-scoped identity check; no version/report payload hydration."""
        self.ensure_ready()
        with closing(self._connect()) as conn:
            return conn.execute(
                "SELECT 1 FROM algorithms WHERE project_id=? AND id=? LIMIT 1",
                (self.project_id, str(algorithm_id)),
            ).fetchone() is not None

    # -- history-reference evidence (read-only; never initializes) ---------
    # These serve the material impact index, the training-history freshness
    # proof and conversion-catalog reference protection. They are deliberately
    # side-effect free: a read projection must not migrate/create the catalog
    # just to answer whether historical algorithm references exist.
    def _readonly_history_connection(self) -> sqlite3.Connection | None:
        if not self.db_path.is_file():
            return None
        connection = sqlite3.connect(
            self.db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5
        )
        connection.row_factory = sqlite3.Row
        return connection

    def history_revision(self) -> str | None:
        connection = self._readonly_history_connection()
        if connection is None:
            return None
        with closing(connection) as conn:
            try:
                row = conn.execute(
                    "SELECT value FROM algorithm_store_meta WHERE key='algorithm_revision'"
                ).fetchone()
            except sqlite3.Error:
                return None
        return None if row is None else str(row[0])

    def retirement_weight_cache_count(self, paths: Sequence[str], *, excluding: tuple[str, str] | None = None) -> int | None:
        """Count exact Weight path bindings without creating or migrating a catalog."""
        connection = self._readonly_history_connection()
        if connection is None:
            return None
        with closing(connection) as conn:
            row = conn.execute(
                """SELECT COUNT(*) FROM algorithm_versions v JOIN algorithms a ON a.id=v.algorithm_id
                   JOIN json_each(CASE WHEN json_type(v.payload_json, '$.external_weights')='array'
                                       THEN json_extract(v.payload_json, '$.external_weights') ELSE '[]' END) w
                   WHERE a.project_id=? AND NOT (v.algorithm_id=? AND v.id=?)
                     AND CASE WHEN w.type='object' THEN json_extract(w.value, '$.local_path') END
                         IN (SELECT value FROM json_each(?))""",
                (self.project_id, *(excluding or ("", "")), json.dumps(paths)),
            ).fetchone()
            return int(row[0])

    def history_has_versions(self) -> bool | None:
        """True/False when the catalog can be read; None when it proves nothing."""
        connection = self._readonly_history_connection()
        if connection is None:
            return None
        with closing(connection) as conn:
            try:
                if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='algorithm_versions' LIMIT 1"
                ).fetchone() is None:
                    return None
                return conn.execute(
                    "SELECT 1 FROM algorithm_versions LIMIT 1"
                ).fetchone() is not None
            except sqlite3.Error:
                return None

    def history_algorithm_payloads(
        self, *, after: str | None = None, limit: int = 200
    ) -> list[tuple[str, dict]]:
        page = self._history_page_size(limit)
        return self._history_payload_page(
            "SELECT id, payload_json FROM algorithms WHERE id > ? "
            "ORDER BY id ASC LIMIT ?",
            after,
            page,
        )

    def history_version_payloads(
        self, *, after: str | None = None, limit: int = 200
    ) -> list[tuple[str, dict]]:
        page = self._history_page_size(limit)
        return self._history_payload_page(
            "SELECT id, payload_json FROM algorithm_versions WHERE id > ? "
            "ORDER BY id ASC LIMIT ?",
            after,
            page,
        )

    @staticmethod
    def _history_page_size(limit: int) -> int:
        page = int(limit)
        if not 1 <= page <= 500:
            raise ValueError("history payload page size must be 1..500")
        return page

    def _history_payload_page(
        self, query: str, after: str | None, limit: int
    ) -> list[tuple[str, dict]]:
        connection = self._readonly_history_connection()
        if connection is None:
            return []
        rows: list[tuple[str, dict]] = []
        with closing(connection) as conn:
            for row in conn.execute(query, ("" if after is None else str(after), limit)):
                rows.append((str(row["id"]), self._json_object(row["payload_json"])))
        return rows

    def create_algorithm(self, item: Mapping[str, Any]) -> dict:
        self.ensure_ready()
        value = dict(item)
        algorithm_id = str(value.get("id") or "").strip()
        name = str(value.get("name") or "").strip()
        if not algorithm_id or not name:
            raise PlatformError("ALGORITHM_ID_REQUIRED", "算法数据不完整", "创建算法需要稳定 ID 和名称。", "请刷新后重试。", 409)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                duplicate = conn.execute(
                    "SELECT id FROM algorithms WHERE project_id=? AND lower(trim(name))=lower(trim(?)) LIMIT 1",
                    (self.project_id, name),
                ).fetchone()
                if duplicate is not None:
                    raise PlatformError("ALGORITHM_NAME_EXISTS", "算法名称已存在", f"当前项目中已经存在名为“{name}”的算法。", "请使用不同名称，或编辑已有算法。", 409)
                sort_index = int(conn.execute(
                    "SELECT COALESCE(MIN(sort_index),0)-1 FROM algorithms WHERE project_id=?",
                    (self.project_id,),
                ).fetchone()[0])
                self._insert_algorithm_conn(conn, value, sort_index)
                self._replace_analyses_conn(conn, algorithm_id, value)
                self._bump_revision(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return value

    def patch_algorithm(self, algorithm_id: str, patch: Mapping[str, Any], *, replace_analyses: bool = False) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._read_one_conn(conn, algorithm_id)
                if existing is None:
                    raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                self._refuse_active_retirement(conn, algorithm_id)
                merged = dict(existing)
                merged.update(dict(patch))
                proposed_name = str(merged.get("name") or "").strip()
                duplicate = conn.execute(
                    "SELECT id FROM algorithms WHERE project_id=? AND id<>? AND lower(trim(name))=lower(trim(?)) LIMIT 1",
                    (self.project_id, algorithm_id, proposed_name),
                ).fetchone()
                if duplicate is not None:
                    raise PlatformError("ALGORITHM_NAME_EXISTS", "算法名称已存在", f"算法名称“{proposed_name}”已被使用。", "请使用不同名称。", 409)
                self._update_algorithm_conn(conn, merged)
                if replace_analyses:
                    self._replace_analyses_conn(conn, algorithm_id, merged)
                self._bump_revision(conn)
                stored = self._read_one_conn(conn, algorithm_id)
                # A timestamp-only or no-op patch is not a business change and
                # must not invalidate a concurrent rollback plan.
                if _business_change(existing, stored):
                    self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return merged

    def delete_algorithm(self, algorithm_id: str) -> None:
        self.ensure_ready()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._refuse_active_retirement(conn, str(algorithm_id))
                cursor = conn.execute("DELETE FROM algorithms WHERE project_id=? AND id=?", (self.project_id, str(algorithm_id)))
                if cursor.rowcount != 1:
                    raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                self._bump_revision(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def attach_version(self, algorithm_id: str, version: Mapping[str, Any], *, make_current: bool = True) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        value = dict(version)
        version_id = str(value.get("id") or "").strip()
        if not version_id:
            raise PlatformError("ALGORITHM_VERSION_ID_REQUIRED", "算法版本缺少 ID", algorithm_id, "请重新归档训练版本。", 409)
        task_id = str(value.get("task_id") or value.get("job_id") or value.get("training_job_id") or "").strip()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM algorithms WHERE project_id=? AND id=?", (self.project_id, algorithm_id)).fetchone() is None:
                    raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                # A retired version keeps its tombstone forever: a late training
                # archive (or a retry that arrives after the retirement) must not
                # resurrect it.
                from .algorithm_retirement_bridge import is_version_retired

                if is_version_retired(
                    conn, project_id=self.project_id,
                    algorithm_id=algorithm_id, version_id=version_id,
                ):
                    raise PlatformError(
                        "ALGORITHM_VERSION_RETIRED",
                        "版本已退役，禁止重新归档",
                        version_id,
                        "该版本身份已永久退役，请基于当前版本重新训练。",
                        409,
                    )
                gate = conn.execute(
                    "SELECT operation_id, gate_state FROM version_retirements"
                    " WHERE project_id=? AND algorithm_id=? AND gate_state!=''"
                    " AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                    (self.project_id, algorithm_id),
                ).fetchone()
                if gate is not None:
                    raise PlatformError(
                        "RETIREMENT_IN_PROGRESS",
                        "算法正在退役，禁止归档新版本",
                        f"{gate['operation_id']}:{gate['gate_state']}",
                        "请等待退役完成或处理该操作后再归档。",
                        409,
                    )
                if task_id:
                    duplicate = conn.execute(
                        "SELECT * FROM algorithm_versions WHERE algorithm_id=? AND training_job_id=? LIMIT 1",
                        (algorithm_id, task_id),
                    ).fetchone()
                    if duplicate is not None:
                        conn.rollback()
                        return self._version_from_row(duplicate)
                if conn.execute("SELECT 1 FROM algorithm_versions WHERE id=?", (version_id,)).fetchone() is not None:
                    raise PlatformError("ALGORITHM_VERSION_ID_DUPLICATED", "算法版本 ID 已存在", version_id, "请检查训练归档幂等状态。", 409)
                sort_index = int(conn.execute(
                    "SELECT COALESCE(MIN(sort_index),0)-1 FROM algorithm_versions WHERE algorithm_id=?",
                    (algorithm_id,),
                ).fetchone()[0])
                self._insert_version_conn(conn, algorithm_id, value, sort_index)
                updated_at = str(value.get("finished_at") or value.get("created_at") or "") or None
                if make_current:
                    conn.execute(
                        "UPDATE algorithms SET current_version_id=?, updated_at=COALESCE(?,updated_at) WHERE project_id=? AND id=?",
                        (version_id, updated_at, self.project_id, algorithm_id),
                    )
                self._bump_revision(conn)
                self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return value

    def attach_version_if_current(
        self,
        algorithm_id: str,
        version: Mapping[str, Any],
        *,
        expected_current_version_id: str | None,
    ) -> dict:
        """Atomically compare the training base and attach one new current version.

        Duplicate training_job_id is resolved first so a crash after the first
        successful attach remains idempotent even though current_version_id now
        points at that same task's version.
        """
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        value = dict(version)
        version_id = str(value.get("id") or "").strip()
        if not version_id:
            raise PlatformError(
                "ALGORITHM_VERSION_ID_REQUIRED",
                "算法版本缺少 ID",
                algorithm_id,
                "请重新归档训练版本。",
                409,
            )
        task_id = str(
            value.get("task_id")
            or value.get("job_id")
            or value.get("training_job_id")
            or ""
        ).strip()
        expected = str(expected_current_version_id or "").strip()

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                algorithm_row = conn.execute(
                    "SELECT current_version_id FROM algorithms "
                    "WHERE project_id=? AND id=?",
                    (self.project_id, algorithm_id),
                ).fetchone()
                if algorithm_row is None:
                    raise PlatformError(
                        "ALGORITHM_NOT_FOUND",
                        "算法不存在",
                        f"找不到算法 {algorithm_id}。",
                        "请刷新算法列表后重试。",
                        404,
                    )
                # The real training-archive entry needs the same retirement guard
                # as attach_version: a gate rejects conflicting archives, and a
                # retired identity can never be resurrected by a late task.
                from .algorithm_retirement_bridge import is_version_retired

                if is_version_retired(
                    conn, project_id=self.project_id,
                    algorithm_id=algorithm_id, version_id=version_id,
                ):
                    raise PlatformError(
                        "ALGORITHM_VERSION_RETIRED", "版本已退役，禁止重新归档",
                        version_id, "该版本身份已永久退役，请基于当前版本重新训练。", 409,
                    )
                gate = conn.execute(
                    "SELECT operation_id, gate_state FROM version_retirements"
                    " WHERE project_id=? AND algorithm_id=? AND gate_state!=''"
                    " AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                    (self.project_id, algorithm_id),
                ).fetchone()
                if gate is not None:
                    raise PlatformError(
                        "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止归档新版本",
                        f"{gate['operation_id']}:{gate['gate_state']}",
                        "请等待退役完成或处理该操作后再归档。",
                        409,
                    )

                if task_id:
                    duplicate = conn.execute(
                        "SELECT * FROM algorithm_versions "
                        "WHERE algorithm_id=? AND training_job_id=? LIMIT 1",
                        (algorithm_id, task_id),
                    ).fetchone()
                    if duplicate is not None:
                        conn.rollback()
                        return self._version_from_row(duplicate)

                for base_id in {str(value.get(key) or "").strip() for key in ("base_version_id", "parent_version_id")} - {""}:
                    if is_version_retired(conn, project_id=self.project_id, algorithm_id=algorithm_id, version_id=base_id):
                        raise PlatformError("ALGORITHM_VERSION_RETIRED", "训练基座版本已退役，禁止归档迟到结果", base_id,
                                            "请基于当前有效版本重新训练。", 409)

                persisted_current = str(
                    algorithm_row["current_version_id"] or ""
                ).strip()
                if expected:
                    if expected != persisted_current:
                        raise PlatformError(
                            "ALGORITHM_VERSION_CONFLICT",
                            "算法当前版本已经发生变化",
                            f"训练任务基于 {expected}，当前实际版本为 {persisted_current}。",
                            "请保留该任务结果用于审计，并基于当前版本重新发起迭代训练。",
                            409,
                        )
                    if not persisted_current:
                        base_exists = conn.execute(
                            "SELECT 1 FROM algorithm_versions "
                            "WHERE algorithm_id=? AND id=?",
                            (algorithm_id, expected),
                        ).fetchone()
                        if base_exists is None:
                            raise PlatformError(
                                "ALGORITHM_VERSION_CONFLICT",
                                "训练基础版本已经不存在",
                                f"训练任务基于 {expected}，但该版本已被删除或回退清理。",
                                "请基于当前有效版本重新发起训练。",
                                409,
                            )
                else:
                    any_version = conn.execute(
                        "SELECT 1 FROM algorithm_versions "
                        "WHERE algorithm_id=? LIMIT 1",
                        (algorithm_id,),
                    ).fetchone()
                    if persisted_current:
                        actual = persisted_current or "<legacy-inferred>"
                        raise PlatformError(
                            "ALGORITHM_VERSION_CONFLICT",
                            "首训任务的算法版本状态已经变化",
                            f"任务创建时没有基础版本，当前已存在版本 {actual}。",
                            "请按迭代训练重新提交任务，不能让旧首训覆盖当前版本。",
                            409,
                        )

                if conn.execute(
                    "SELECT 1 FROM algorithm_versions WHERE id=?",
                    (version_id,),
                ).fetchone() is not None:
                    raise PlatformError(
                        "ALGORITHM_VERSION_ID_DUPLICATED",
                        "算法版本 ID 已存在",
                        version_id,
                        "请检查训练归档幂等状态。",
                        409,
                    )
                sort_index = int(
                    conn.execute(
                        "SELECT COALESCE(MIN(sort_index),0)-1 "
                        "FROM algorithm_versions WHERE algorithm_id=?",
                        (algorithm_id,),
                    ).fetchone()[0]
                )
                self._insert_version_conn(conn, algorithm_id, value, sort_index)
                updated_at = str(
                    value.get("finished_at") or value.get("created_at") or ""
                ) or None
                conn.execute(
                    "UPDATE algorithms SET current_version_id=?, "
                    "updated_at=COALESCE(?,updated_at) "
                    "WHERE project_id=? AND id=?",
                    (version_id, updated_at, self.project_id, algorithm_id),
                )
                self._bump_revision(conn)
                self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return value

    def patch_version(self, algorithm_id: str, version_id: str, patch: Mapping[str, Any], *, now: str,
                      expected: Mapping[str, Any] | None = None) -> dict:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        version_id = str(version_id)
        self._reject_legacy_remote_field_mutation(patch)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # A version under retirement (or already retired) must not be
                # mutated by a normal patch: the retirement plan is bound to the
                # revision and the content it saw.
                from .algorithm_retirement_bridge import is_version_retired

                if is_version_retired(
                    conn, project_id=self.project_id,
                    algorithm_id=algorithm_id, version_id=version_id,
                ):
                    raise PlatformError(
                        "ALGORITHM_VERSION_RETIRED", "版本已退役，禁止修改",
                        version_id, "退役版本保持不可变。", 409,
                    )
                gate = conn.execute(
                    "SELECT operation_id, gate_state FROM version_retirements"
                    " WHERE project_id=? AND algorithm_id=? AND gate_state!=''"
                    " AND stage NOT IN ('COMPLETED','CANCELLED') LIMIT 1",
                    (self.project_id, algorithm_id),
                ).fetchone()
                if gate is not None:
                    raise PlatformError(
                        "RETIREMENT_IN_PROGRESS", "算法正在退役，禁止修改版本",
                        f"{gate['operation_id']}:{gate['gate_state']}",
                        "请等待退役完成或处理该操作后再修改。", 409,
                    )
                row = conn.execute("SELECT * FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, version_id)).fetchone()
                if row is None:
                    if conn.execute("SELECT 1 FROM algorithms WHERE project_id=? AND id=?", (self.project_id, algorithm_id)).fetchone() is None:
                        raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                    raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {version_id}。", "请刷新版本列表后重试。", 404)
                before_record = self._version_from_row(row)
                value = self._version_from_row(row)
                if expected and any(
                    value.get(field) != wanted for field, wanted in expected.items()
                ):
                    raise PlatformError(
                        "ALGORITHM_VERSION_CONFLICT", "版本已发生变化",
                        version_id, "请重新读取版本后重试。", 409,
                    )
                value.update(dict(patch))
                value["updated_at"] = now
                self._update_version_conn(
                    conn,
                    algorithm_id,
                    value,
                    row["sort_index"],
                    preserved_legacy_remote_fields={
                        field: value.get(field)
                        for field in _LEGACY_REMOTE_VERSION_FIELDS
                    },
                )
                conn.execute("UPDATE algorithms SET updated_at=? WHERE project_id=? AND id=?", (now, self.project_id, algorithm_id))
                self._bump_revision(conn)
                stored_row = conn.execute(
                    "SELECT * FROM algorithm_versions WHERE algorithm_id=? AND id=?",
                    (algorithm_id, version_id),
                ).fetchone()
                stored = self._version_from_row(stored_row) if stored_row is not None else None
                if stored is not None and _business_change(before_record, stored):
                    # ``updated_at`` is the only difference a no-op patch makes.
                    self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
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
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                algorithm = self._read_one_conn(conn, algorithm_id)
                if algorithm is None:
                    raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                persisted_current = str(algorithm.get("current_version_id") or "")
                if persisted_current != expected_current_version_id:
                    raise PlatformError("ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化", f"请求基于 {expected_current_version_id}，当前实际版本为 {persisted_current}。", "请刷新算法版本列表后重新确认。", 409)
                target = conn.execute("SELECT 1 FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, target_version_id)).fetchone()
                if target is None:
                    raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {target_version_id}。", "请刷新版本列表后重试。", 404)
                # The hard product rule: only the adjacent surviving version may
                # be restored, and this check runs before any pointer move or
                # version deletion inside this transaction.
                from .algorithm_retirement_bridge import authoritative_previous_version_id

                version_rows = conn.execute(
                    "SELECT id, version_no FROM algorithm_versions WHERE algorithm_id=?",
                    (algorithm_id,),
                ).fetchall()
                previous = authoritative_previous_version_id(
                    [dict(row) for row in version_rows], expected_current_version_id,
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
                current_row = conn.execute("SELECT * FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, expected_current_version_id)).fetchone()
                if current_row is None:
                    raise PlatformError("ALGORITHM_VERSION_CONFLICT", "当前版本记录已发生变化", expected_current_version_id, "请刷新后重试。", 409)
                removed = self._version_from_row(current_row) if delete_current_version else None
                payload = self._json_object(conn.execute("SELECT payload_json FROM algorithms WHERE id=?", (algorithm_id,)).fetchone()[0])
                operations = list(payload.get("version_operations") or [])
                operations.append(dict(operation))
                payload["version_operations"] = operations
                conn.execute(
                    "UPDATE algorithms SET current_version_id=?, updated_at=?, payload_json=? WHERE project_id=? AND id=?",
                    (target_version_id, now, self._dumps(payload), self.project_id, algorithm_id),
                )
                if delete_current_version:
                    conn.execute("DELETE FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, expected_current_version_id))
                self._bump_revision(conn)
                self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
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
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, version_id)).fetchone()
                if row is None:
                    raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {version_id}。", "请刷新版本列表后重试。", 404)
                current = conn.execute("SELECT current_version_id,payload_json FROM algorithms WHERE project_id=? AND id=?", (self.project_id, algorithm_id)).fetchone()
                if current is None:
                    raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
                persisted_current = str(current["current_version_id"] or "")
                if persisted_current != str(expected_current_version_id or ""):
                    raise PlatformError("ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化", f"请求基于 {expected_current_version_id}，当前实际版本为 {persisted_current}。", "请刷新后重试。", 409)
                if version_id == persisted_current:
                    raise PlatformError("ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本", f"版本 {version_id} 当前正在作为算法默认版本。", "请先回退到另一个有效版本，再删除该版本。", 409)
                payload = self._json_object(current["payload_json"])
                operations = list(payload.get("version_operations") or [])
                operations.append(dict(operation))
                payload["version_operations"] = operations
                conn.execute("DELETE FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, version_id))
                conn.execute("UPDATE algorithms SET updated_at=?, payload_json=? WHERE project_id=? AND id=?", (now, self._dumps(payload), self.project_id, algorithm_id))
                self._bump_revision(conn)
                self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return self._version_from_row(row)

    def update_version_operation(self, algorithm_id: str, operation_id: str, patch: Mapping[str, Any]) -> None:
        self.ensure_ready()
        algorithm_id = str(algorithm_id)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT payload_json FROM algorithms WHERE project_id=? AND id=?", (self.project_id, algorithm_id)).fetchone()
                if row is None:
                    raise PlatformError("ALGORITHM_CLEANUP_STATE_LOST", "清理状态无法保存", f"算法 {algorithm_id} 不存在。", "请检查版本操作审计。", 500)
                payload = self._json_object(row["payload_json"])
                operations = list(payload.get("version_operations") or [])
                operation = next((item for item in operations if str(item.get("id") or "") == str(operation_id)), None)
                if operation is None:
                    raise PlatformError("ALGORITHM_CLEANUP_STATE_LOST", "清理审计不存在", f"找不到操作记录 {operation_id}。", "请检查算法版本操作审计。", 500)
                operation.update(dict(patch))
                payload["version_operations"] = operations
                conn.execute("UPDATE algorithms SET payload_json=? WHERE project_id=? AND id=?", (self._dumps(payload), self.project_id, algorithm_id))
                self._bump_revision(conn)
                self._bump_algorithm_revision(conn, algorithm_id)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def sync_external_algorithms(self, incoming: Mapping[str, Mapping[str, Any]], *, provider: str, synced_at: str,
                                 observe_absence: bool = True) -> dict[str, int]:
        self.ensure_ready()
        provider = str(provider).upper()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                gated = {
                    str(row["algorithm_id"]) for row in conn.execute(
                        "SELECT algorithm_id FROM version_retirements WHERE project_id=? AND gate_state!=''",
                        (self.project_id,),
                    )
                }
                rows = conn.execute(
                    "SELECT id,external_product_id FROM algorithms WHERE project_id=? AND upper(COALESCE(source_type,''))='EXTERNAL' AND upper(COALESCE(provider_type,''))=?",
                    (self.project_id, provider),
                ).fetchall()
                existing = {str(row["external_product_id"] or ""): str(row["id"]) for row in rows if row["external_product_id"]}
                added = updated = unchanged = deleted = 0
                for product_id, master_raw in incoming.items():
                    master = dict(master_raw)
                    master.update(external_deletion_status="NORMAL", external_deletion_since="",
                                  external_deletion_reason="", external_cleanup_operation_id="")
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
                        sort_index = int(conn.execute("SELECT COALESCE(MIN(sort_index),0)-1 FROM algorithms WHERE project_id=?", (self.project_id,)).fetchone()[0])
                        self._insert_algorithm_conn(conn, item, sort_index)
                        self._replace_analyses_conn(conn, str(item["id"]), item)
                        added += 1
                        continue
                    current = self._read_one_conn(conn, algorithm_id)
                    if current is None:
                        continue
                    # A provider observation cannot revoke a confirmed cleanup
                    # generation. Only an explicit recovery procedure may do so.
                    if current.get("external_delete_pending") is True:
                        unchanged += 1
                        continue
                    if current.get("external_deletion_status") == "SUSPECTED_DELETED":
                        master["external_deletion_history"] = [*(current.get("external_deletion_history") or []),
                            {"state": "NORMAL", "observed_at": synced_at, "source": "product_reappeared"}]
                    # Observation metadata and local derivative/version state do
                    # not constitute an external master-data graph change.
                    # In particular, external_last_synced_at advances on every
                    # successful sync but must not invalidate Bootstrap caches.
                    compare_ignored = {
                        "id",
                        "current_version_id",
                        "versions",
                        "version_operations",
                        "created_at",
                        "updated_at",
                        "external_last_synced_at",
                    }
                    list_fields = {
                        "external_analyses",
                        "external_analysis_ids",
                        "external_compute_platform_ids",
                    }

                    def comparable(key: str, value: Any) -> Any:
                        if key == "external_analyses":
                            rows = [
                                dict(row)
                                for row in (value or [])
                                if isinstance(row, Mapping)
                            ]
                            return sorted(
                                rows,
                                key=lambda row: (
                                    str(row.get("analysis_id") or row.get("analysisId") or ""),
                                    self._dumps(row),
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
                    # external master data must never rewrite the platform's stable algorithm id
                    merged["id"] = algorithm_id
                    merged["external_last_synced_at"] = synced_at
                    if changed:
                        merged["updated_at"] = synced_at
                        self._update_algorithm_conn(conn, merged)
                        self._replace_analyses_conn(conn, algorithm_id, merged)
                        self._bump_algorithm_revision(conn, algorithm_id)
                        updated += 1
                    else:
                        # Freshness metadata is durable but intentionally does
                        # not move algorithm_revision or algorithm.updated_at.
                        conn.execute(
                            "UPDATE algorithms SET external_last_synced_at=? "
                            "WHERE project_id=? AND id=?",
                            (synced_at, self.project_id, algorithm_id),
                        )
                        unchanged += 1
                incoming_ids = {str(key) for key in incoming}
                suspected = 0
                new_suspicions = 0
                for row in rows:
                    pid = str(row["external_product_id"] or "")
                    if not observe_absence or pid in incoming_ids or str(row["id"]) in gated:
                        continue
                    current = self._read_one_conn(conn, str(row["id"]))
                    if current is None or current.get("external_delete_pending") is True:
                        continue
                    suspicion_changed = False
                    if current.get("external_deletion_status") != "SUSPECTED_DELETED":
                        new_suspicions += 1
                        suspicion_changed = True
                        current.update(external_deletion_status="SUSPECTED_DELETED",
                                       external_deletion_since=synced_at,
                                       external_deletion_reason="本次产品列表未包含该产品；缺少权威删除证据，保留全部成果")
                        current["external_deletion_history"] = [*(current.get("external_deletion_history") or []),
                            {"state": "SUSPECTED_DELETED", "observed_at": synced_at, "source": "product_list_observation",
                             "authoritative": False}]
                    # Fresh observation metadata is durable without changing the
                    # business graph/revision or repeating the suspicion event.
                    current["external_deletion_checked_at"] = synced_at
                    self._update_algorithm_conn(conn, current)
                    if suspicion_changed:
                        # The deletion suspicion is business state: a rollback plan
                        # prepared before it must not compare equal afterwards.
                        self._bump_algorithm_revision(conn, str(row["id"]))
                    suspected += 1
                if added or updated or deleted or new_suspicions:
                    self._bump_revision(conn)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return {
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "suspected_deleted": suspected,
            "deleted": deleted,
            # Compatibility field for older UI/history readers. Missing remote
            # products are no longer represented as inactive tombstones.
            "inactivated": 0,
            "total": len(incoming),
        }

    def _read_one_conn(self, conn: sqlite3.Connection, algorithm_id: str) -> dict | None:
        row = conn.execute("SELECT * FROM algorithms WHERE project_id=? AND id=?", (self.project_id, str(algorithm_id))).fetchone()
        if row is None:
            return None
        item = self._json_object(row["payload_json"])
        item.update({"id": row["id"], "name": row["name"], "remark": row["remark"] or "", "industry": row["industry"] or "", "algorithm_type": row["algorithm_type"] or "", "current_version_id": row["current_version_id"], "created_at": row["created_at"], "updated_at": row["updated_at"]})
        self._overlay_optional(item, row, ("source_type", "provider_type", "external_product_id", "external_product_code", "external_category_id", "external_analysis_id", "external_active", "master_data_readonly", "external_last_synced_at"))
        if str(item.get("source_type") or "").upper() == "EXTERNAL":
            item.setdefault("external_analysis_id", "")
        versions = conn.execute("SELECT * FROM algorithm_versions WHERE algorithm_id=? ORDER BY sort_index ASC, id ASC", (row["id"],)).fetchall()
        item["versions"] = [self._version_from_row(v) for v in versions]
        analyses = conn.execute("SELECT * FROM algorithm_external_analyses WHERE algorithm_id=? ORDER BY sort_index ASC, external_analysis_id ASC", (row["id"],)).fetchall()
        if analyses:
            item["external_analyses"] = [self._analysis_from_row(a) for a in analyses]
            item["external_analysis_ids"] = self._trainable_analysis_ids(item, analyses)
        elif str(item.get("source_type") or "").upper() == "EXTERNAL":
            item.setdefault("external_analysis_ids", [])
        item.setdefault("version_operations", [])
        return item

    def _algorithm_payload(self, item: Mapping[str, Any]) -> dict:
        payload = dict(item)
        payload.pop("versions", None)
        payload.pop("external_analyses", None)
        # The per-algorithm revision is authoritative column state. A caller may
        # never smuggle its own value into the payload and have it read back as
        # if the server had issued it.
        payload.pop("algorithm_revision", None)
        for key in ("id", "name", "remark", "industry", "algorithm_type", "current_version_id", "source_type", "provider_type", "external_product_id", "external_product_code", "external_category_id", "external_analysis_id", "external_active", "master_data_readonly", "external_last_synced_at", "created_at", "updated_at"):
            payload.pop(key, None)
        return payload

    def refuse_retired_version_mutation(self, algorithm_id: str, version_id: str) -> None:
        if not self.db_path.is_file():
            raise PlatformError(
                "RETIREMENT_AUTHORITY_UNAVAILABLE", "无法读取权威退役状态",
                str(self.project_id), "请恢复算法目录后重试。", 503,
            )
        try:
            with closing(self._connect()) as connection:
                retired = connection.execute(
                    "SELECT state FROM version_retirement_tombstones"
                    " WHERE project_id=? AND algorithm_id=? AND version_id=?",
                    (self.project_id, algorithm_id, version_id),
                ).fetchone()
                if retired is not None:
                    raise PlatformError(
                        "ALGORITHM_VERSION_RETIRED", "算法版本已退役",
                        f"{version_id}:{retired['state']}", "请刷新算法版本列表。", 409,
                    )
                self._refuse_active_retirement(connection, algorithm_id)
        except sqlite3.Error as error:
            raise PlatformError(
                "RETIREMENT_AUTHORITY_UNAVAILABLE", "无法读取权威退役状态",
                str(self.project_id), "请恢复算法目录后重试。", 503,
            ) from error

    def _refuse_active_retirement(self, conn: sqlite3.Connection, algorithm_id: str | None = None) -> None:
        query = "SELECT operation_id,gate_state FROM version_retirements WHERE project_id=? AND gate_state!=''"
        params = (self.project_id,)
        if algorithm_id is not None:
            query += " AND algorithm_id=?"
            params += (algorithm_id,)
        gate = conn.execute(query + " LIMIT 1", params).fetchone()
        if gate is not None:
            raise PlatformError(
                "RETIREMENT_IN_PROGRESS", "算法版本正在退役",
                f"{gate['operation_id']}:{gate['gate_state']}",
                "请等待退役操作收敛后重试。", 409,
            )

    def _refuse_retired_identity(self, conn: sqlite3.Connection, algorithm_id: str) -> None:
        """A retired stable identity is never reused, by any insert path."""
        try:
            row = conn.execute(
                "SELECT 1 FROM version_retirement_tombstones"
                " WHERE project_id=? AND algorithm_id=? LIMIT 1",
                (self.project_id, str(algorithm_id)),
            ).fetchone()
        except sqlite3.OperationalError as error:
            raise PlatformError(
                "RETIREMENT_AUTHORITY_UNAVAILABLE", "无法读取权威退役状态",
                str(self.project_id), "请恢复算法目录后重试。", 503,
            ) from error
        if row is not None:
            raise PlatformError(
                "ALGORITHM_IDENTITY_RETIRED",
                "算法身份已退役，禁止重新创建",
                str(algorithm_id),
                "退役身份不会被复用；请使用新的稳定身份。",
                409,
            )

    def _insert_algorithm_conn(self, conn: sqlite3.Connection, item: Mapping[str, Any], sort_index: int) -> None:
        self._refuse_retired_identity(conn, str(item.get("id")))
        conn.execute(
            """INSERT INTO algorithms (id,project_id,name,remark,industry,algorithm_type,current_version_id,source_type,provider_type,external_product_id,external_product_code,external_category_id,external_analysis_id,external_active,master_data_readonly,external_last_synced_at,created_at,updated_at,sort_index,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (str(item.get("id")), self.project_id, str(item.get("name") or ""), str(item.get("remark") or ""), str(item.get("industry") or ""), str(item.get("algorithm_type") or ""), self._nullable_text(item.get("current_version_id")), self._nullable_text(item.get("source_type")), self._nullable_text(item.get("provider_type")), self._nullable_text(item.get("external_product_id")), self._nullable_text(item.get("external_product_code")), self._nullable_text(item.get("external_category_id")), self._nullable_text(item.get("external_analysis_id")), self._nullable_bool(item.get("external_active")), self._nullable_bool(item.get("master_data_readonly")), self._nullable_text(item.get("external_last_synced_at")), self._nullable_text(item.get("created_at")), self._nullable_text(item.get("updated_at")), int(sort_index), self._dumps(self._algorithm_payload(item))),
        )

    def _update_algorithm_conn(self, conn: sqlite3.Connection, item: Mapping[str, Any]) -> None:
        conn.execute(
            """UPDATE algorithms SET name=?,remark=?,industry=?,algorithm_type=?,current_version_id=?,source_type=?,provider_type=?,external_product_id=?,external_product_code=?,external_category_id=?,external_analysis_id=?,external_active=?,master_data_readonly=?,external_last_synced_at=?,created_at=?,updated_at=?,payload_json=? WHERE project_id=? AND id=?""",
            (str(item.get("name") or ""), str(item.get("remark") or ""), str(item.get("industry") or ""), str(item.get("algorithm_type") or ""), self._nullable_text(item.get("current_version_id")), self._nullable_text(item.get("source_type")), self._nullable_text(item.get("provider_type")), self._nullable_text(item.get("external_product_id")), self._nullable_text(item.get("external_product_code")), self._nullable_text(item.get("external_category_id")), self._nullable_text(item.get("external_analysis_id")), self._nullable_bool(item.get("external_active")), self._nullable_bool(item.get("master_data_readonly")), self._nullable_text(item.get("external_last_synced_at")), self._nullable_text(item.get("created_at")), self._nullable_text(item.get("updated_at")), self._dumps(self._algorithm_payload(item)), self.project_id, str(item.get("id"))),
        )

    @staticmethod
    def _reject_legacy_remote_field_mutation(version: Mapping[str, Any]) -> None:
        attempted = sorted(_LEGACY_REMOTE_VERSION_FIELDS.intersection(version.keys()))
        if attempted:
            raise PlatformError(
                "ALGORITHM_VERSION_LEGACY_REMOTE_FIELD_READ_ONLY",
                "旧外部发布字段为只读迁移数据",
                "、".join(attempted),
                "请通过 ExternalPublicationRepository 修改 provider-specific 发布状态；AlgorithmSqlStore 仅保留历史值供迁移读取。",
                409,
            )

    def _insert_version_conn(
        self,
        conn: sqlite3.Connection,
        algorithm_id: str,
        version: Mapping[str, Any],
        sort_index: int,
        *,
        allow_legacy_remote_fields: bool = False,
    ) -> None:
        version = self._canonical_training_version(version)
        if not allow_legacy_remote_fields:
            self._reject_legacy_remote_field_mutation(version)
        external_id = str(version.get("external_version_id") or "").strip()
        if external_id and conn.execute(
            "SELECT 1 FROM version_retirement_tombstones"
            " WHERE project_id=? AND external_algo_version_id=? LIMIT 1",
            (self.project_id, external_id),
        ).fetchone() is not None:
            raise PlatformError(
                "ALGORITHM_VERSION_RETIRED", "外部算法版本已退役", external_id,
                "请同步当前存续版本。", 409,
            )
        conn.execute(
            """INSERT INTO algorithm_versions (id,algorithm_id,version_name,version_no,training_job_id,framework,training_status,stored_path,model_name,artifact_verified,trainable,external_analysis_id,external_algo_version_id,external_publish_status,created_at,finished_at,sort_index,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (str(version.get("id")), algorithm_id, self._nullable_text(version.get("version_name")), self._nullable_text(version.get("version_no")), self._nullable_text(version.get("task_id") or version.get("job_id") or version.get("training_job_id")), self._nullable_text(version.get("framework")), self._nullable_text(version.get("training_status") or version.get("status")), self._nullable_text(version.get("stored_path")), self._nullable_text(version.get("model_name")), self._nullable_bool(version.get("artifact_verified")), self._nullable_bool(version.get("trainable")), self._nullable_text(version.get("external_analysis_id")), self._nullable_text(version.get("external_algo_version_id")), self._nullable_text(version.get("external_publish_status")), self._nullable_text(version.get("created_at")), self._nullable_text(version.get("finished_at")), int(sort_index), self._dumps(dict(version))),
        )

    def _update_version_conn(
        self,
        conn: sqlite3.Connection,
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
        conn.execute("DELETE FROM algorithm_versions WHERE algorithm_id=? AND id=?", (algorithm_id, str(version.get("id"))))
        self._insert_version_conn(
            conn,
            algorithm_id,
            preserved,
            sort_index,
            allow_legacy_remote_fields=True,
        )

    def _replace_analyses_conn(self, conn: sqlite3.Connection, algorithm_id: str, item: Mapping[str, Any]) -> None:
        conn.execute("DELETE FROM algorithm_external_analyses WHERE algorithm_id=?", (algorithm_id,))
        analyses = [dict(a) for a in (item.get("external_analyses") or []) if isinstance(a, Mapping)]
        if not analyses:
            analyses = [{"analysis_id": str(value)} for value in (item.get("external_analysis_ids") or []) if str(value or "").strip()]
        default_analysis_id = str(item.get("external_analysis_id") or "")
        seen: set[str] = set()
        for index, analysis in enumerate(analyses):
            analysis_id = str(analysis.get("analysis_id") or analysis.get("analysisId") or "").strip()
            if not analysis_id or analysis_id in seen:
                continue
            seen.add(analysis_id)
            compute_platform_ids = analysis.get("compute_platform_ids") or analysis.get("computePlatformIds") or []
            conn.execute(
                """INSERT INTO algorithm_external_analyses (algorithm_id,external_analysis_id,analysis_name,analysis_type,is_default,active,compute_platform_ids_json,sort_index,payload_json) VALUES (?,?,?,?,?,?,?,?,?)""",
                (algorithm_id, analysis_id, self._nullable_text(analysis.get("analysis_name") or analysis.get("analysisName")), self._nullable_text(analysis.get("analysis_type") or analysis.get("analysisType")), 1 if analysis_id == default_analysis_id else 0, 1 if self._analysis_is_active(analysis) else 0, self._dumps(list(compute_platform_ids) if isinstance(compute_platform_ids, (list, tuple, set)) else []), index, self._dumps(analysis)),
            )

    def migration_status(self) -> dict[str, Any]:
        self.ensure_ready()
        with self._connect() as conn:
            algorithm_count = int(conn.execute("SELECT COUNT(*) FROM algorithms").fetchone()[0])
            version_count = int(conn.execute("SELECT COUNT(*) FROM algorithm_versions").fetchone()[0])
            analysis_count = int(conn.execute("SELECT COUNT(*) FROM algorithm_external_analyses").fetchone()[0])
            return {
                "backend": "sqlite",
                "db_path": str(self.db_path),
                "legacy_json_path": str(self.json_path),
                "legacy_backup_path": str(self.backup_path),
                "legacy_backup_exists": self.backup_path.exists(),
                "algorithm_count": algorithm_count,
                "version_count": version_count,
                "external_analysis_count": analysis_count,
                "schema_version": int(self._meta(conn, "schema_version") or SCHEMA_VERSION),
                "algorithm_revision": int(self._meta(conn, "algorithm_revision") or 0),
                "legacy_json_migrated": self._meta(conn, "legacy_json_migrated") == "1",
            }

    # -- external algorithm cleanup ledger ---------------------------------
    # The cleanup ledger and the algorithm retirement flags are one atomic
    # transaction, so this SQL lives here, with the other SQL of this store, and
    # is reached through the provider contract instead of a private connection.
    def cleanup_ensure_schema(self) -> None:
        self.ensure_ready()
        with closing(self._connect()) as db:
            db.executescript(CLEANUP_SCHEMA)

    @staticmethod
    def _cleanup_payload(row) -> dict | None:
        return json.loads(row["payload_json"]) if row else None

    def cleanup_get(self, operation_id: str) -> dict | None:
        self.ensure_ready()
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM external_algorithm_cleanup WHERE operation_id=?",
                (str(operation_id),),
            ).fetchone()
        return self._cleanup_payload(row)

    def cleanup_list(self) -> list[dict]:
        self.ensure_ready()
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM external_algorithm_cleanup ORDER BY created_at,operation_id"
            ).fetchall()
        return [self._cleanup_payload(row) for row in rows]

    def cleanup_summary(self, *, project_id: str, suspected_state: str) -> dict[str, int]:
        self.ensure_ready()
        with closing(self._connect()) as db:
            counts = {
                str(row[0]): int(row[1])
                for row in db.execute(
                    "SELECT state,COUNT(*) FROM external_algorithm_cleanup GROUP BY state"
                )
            }
            counts[suspected_state] = int(
                db.execute(
                    "SELECT COUNT(*) FROM algorithms WHERE project_id=? AND "
                    "json_extract(payload_json,'$.external_deletion_status')=?",
                    (str(project_id), str(suspected_state)),
                ).fetchone()[0]
            )
        return counts

    def cleanup_public_operations(
        self, *, project_id: str, suspected_state: str, limit: int, offset: int
    ) -> list[dict]:
        self.ensure_ready()
        with closing(self._connect()) as db:
            rows = db.execute(
                """
                SELECT operation_id,updated_at,'operation' AS kind,payload_json,
                       '' AS id,'' AS name,'' AS external_product_id
                FROM external_algorithm_cleanup
                UNION ALL
                SELECT 'suspect:'||id,
                       COALESCE(json_extract(payload_json,'$.external_deletion_checked_at'),
                                json_extract(payload_json,'$.external_deletion_since')),
                       'suspect',payload_json,id,name,external_product_id
                FROM algorithms WHERE project_id=? AND
                       json_extract(payload_json,'$.external_deletion_status')=?
                ORDER BY updated_at DESC,operation_id DESC LIMIT ? OFFSET ?
                """,
                (str(project_id), str(suspected_state), int(limit), int(offset)),
            ).fetchall()
        result = []
        for row in rows:
            if row["kind"] == "suspect":
                result.append({
                    "kind": "suspect",
                    "row": {
                        "id": row["id"],
                        "name": row["name"],
                        "external_product_id": row["external_product_id"],
                        "payload_json": row["payload_json"],
                    },
                })
            else:
                result.append({"kind": "operation", "operation": self._cleanup_payload(row)})
        return result

    def cleanup_public_operation(
        self, *, project_id: str, operation_id: str, suspected_state: str
    ) -> dict | None:
        """One operation receipt, or the algorithm row behind a ``suspect:`` id."""
        if not str(operation_id).startswith("suspect:"):
            return self.cleanup_get(operation_id)
        self.ensure_ready()
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id,name,external_product_id,payload_json FROM algorithms "
                "WHERE project_id=? AND id=? AND "
                "json_extract(payload_json,'$.external_deletion_status')=?",
                (
                    str(project_id),
                    str(operation_id)[len("suspect:"):],
                    str(suspected_state),
                ),
            ).fetchone()
        if not row:
            return None
        return {
            "kind": "suspect",
            "row": {
                "id": row["id"],
                "name": row["name"],
                "external_product_id": row["external_product_id"],
                "payload_json": row["payload_json"],
            },
        }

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
        """Persist the confirmed intent and the algorithm retirement atomically.

        Returns an outcome instead of raising product errors, so the caller keeps
        the user-facing wording: ``created`` / ``existing`` / ``identity_changed``
        / ``generation_changed``. Anything but ``created``/``existing`` writes
        nothing at all.
        """
        self.ensure_ready()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            old = self._cleanup_payload(db.execute(
                "SELECT * FROM external_algorithm_cleanup WHERE operation_id=?",
                (str(operation_id),),
            ).fetchone())
            if old:
                return {"outcome": "existing", "operation": old}
            row = self._read_one_conn(db, str(algorithm_id))
            if (
                not row
                or row.get("source_type") != "EXTERNAL"
                or row.get("provider_type") != str(provider)
                or str(row.get("external_product_id")) != str(product_id)
            ):
                return {"outcome": "identity_changed", "operation": None}
            active = self._cleanup_payload(db.execute(
                "SELECT * FROM external_algorithm_cleanup WHERE algorithm_id=? "
                "AND product_id=? AND state<>?",
                (str(algorithm_id), str(product_id), str(completed_state)),
            ).fetchone())
            if active:
                if row.get("external_cleanup_operation_id") != active["operation_id"]:
                    return {"outcome": "generation_changed", "operation": None}
                return {"outcome": "existing", "operation": active}
            row.update(dict(algorithm_patch))
            row["external_cleanup_operation_id"] = str(operation_id)
            self._update_algorithm_conn(db, row)
            self._bump_revision(db)
            # The ledger keeps the *verified* algorithm name, never a caller
            # supplied label.
            record = dict(operation)
            record["name"] = str(row.get("name") or algorithm_id)
            value = json.dumps(record, ensure_ascii=False)
            db.execute(
                "INSERT INTO external_algorithm_cleanup VALUES(?,?,?,?,?,?,?)",
                (
                    str(operation_id), str(algorithm_id), str(product_id),
                    str(record["state"]), value, str(now), str(now),
                ),
            )
            db.commit()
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
        """Advance one cleanup receipt, keeping algorithm status in the same txn."""
        if str(project_id) != str(self.project_id):
            raise PlatformError(
                "ALGORITHM_CLEANUP_PROJECT_MISMATCH",
                "cleanup operation belongs to another project",
                f"requested={project_id!r} bound={self.project_id!r}",
                "use the project that owns this algorithm.",
                409,
            )
        immutable = {
            "project_id", "operation_id", "algorithm_id", "product_id",
            "generation", "created_at",
        }
        rewritten = immutable.intersection(patch)
        if rewritten:
            raise PlatformError(
                "ALGORITHM_CLEANUP_IDENTITY_IMMUTABLE",
                "cleanup identity fields cannot be rewritten",
                f"fields={sorted(rewritten)}",
                "only state, phase and receipt fields may advance.",
                409,
            )
        self.ensure_ready()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            op = self._cleanup_payload(db.execute(
                "SELECT * FROM external_algorithm_cleanup WHERE operation_id=?",
                (str(operation_id),),
            ).fetchone())
            if not op:
                return {"outcome": "missing", "operation": None}
            row = self._read_one_conn(db, str(op["algorithm_id"]))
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
            # Only a real business change advances the revision: updated_at (and
            # the history entry it comes with) is bookkeeping, so an idempotent
            # re-send of the same state must not look like new content.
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
                db.execute(
                    "DELETE FROM algorithms WHERE project_id=? AND id=?",
                    (str(project_id), str(op["algorithm_id"])),
                )
                algorithm_changed = True
            elif row:
                if row.get("external_deletion_status") != op["state"]:
                    row.update(external_deletion_status=op["state"])
                    self._update_algorithm_conn(db, row)
                    algorithm_changed = True
            db.execute(
                "UPDATE external_algorithm_cleanup SET state=?,payload_json=?,updated_at=? "
                "WHERE operation_id=?",
                (
                    op["state"], json.dumps(op, ensure_ascii=False),
                    op["updated_at"], str(operation_id),
                ),
            )
            # The ledger is part of the migrated content: any real change (not an
            # idempotent no-op) must move the algorithm revision, otherwise a V2
            # snapshot would carry different content at the same revision and be
            # rejected as a digest conflict.
            if algorithm_changed or changed:
                self._bump_revision(db)
            db.commit()
        return {"outcome": "updated", "operation": op}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        script = """
            CREATE TABLE IF NOT EXISTS algorithm_store_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS algorithms (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                name TEXT NOT NULL,
                remark TEXT NOT NULL DEFAULT '',
                industry TEXT NOT NULL DEFAULT '',
                algorithm_type TEXT NOT NULL DEFAULT '',
                current_version_id TEXT,
                source_type TEXT,
                provider_type TEXT,
                external_product_id TEXT,
                external_product_code TEXT,
                external_category_id TEXT,
                external_analysis_id TEXT,
                external_active INTEGER,
                master_data_readonly INTEGER,
                external_last_synced_at TEXT,
                created_at TEXT,
                updated_at TEXT,
                sort_index INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS algorithm_versions (
                id TEXT PRIMARY KEY,
                algorithm_id TEXT NOT NULL,
                version_name TEXT,
                version_no TEXT,
                training_job_id TEXT,
                framework TEXT,
                training_status TEXT,
                stored_path TEXT,
                model_name TEXT,
                artifact_verified INTEGER,
                trainable INTEGER,
                external_analysis_id TEXT,
                external_algo_version_id TEXT,
                external_publish_status TEXT,
                created_at TEXT,
                finished_at TEXT,
                sort_index INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL DEFAULT '{}',
                FOREIGN KEY (algorithm_id) REFERENCES algorithms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS algorithm_external_analyses (
                algorithm_id TEXT NOT NULL,
                external_analysis_id TEXT NOT NULL,
                analysis_name TEXT,
                analysis_type TEXT,
                is_default INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                compute_platform_ids_json TEXT NOT NULL DEFAULT '[]',
                sort_index INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY (algorithm_id, external_analysis_id),
                FOREIGN KEY (algorithm_id) REFERENCES algorithms(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_algorithms_project ON algorithms(project_id);
            CREATE INDEX IF NOT EXISTS idx_algorithms_project_sort
                ON algorithms(project_id, sort_index, created_at, id);
            CREATE INDEX IF NOT EXISTS idx_algorithms_source ON algorithms(project_id, source_type);
            CREATE INDEX IF NOT EXISTS idx_algorithms_external_product ON algorithms(provider_type, external_product_id);
            CREATE INDEX IF NOT EXISTS idx_algorithms_external_category ON algorithms(external_category_id);
            CREATE INDEX IF NOT EXISTS idx_versions_algorithm ON algorithm_versions(algorithm_id, sort_index);
            CREATE INDEX IF NOT EXISTS idx_versions_training_job ON algorithm_versions(training_job_id);
            CREATE INDEX IF NOT EXISTS idx_versions_external_id ON algorithm_versions(external_algo_version_id);
            CREATE INDEX IF NOT EXISTS idx_analyses_algorithm_sort
                ON algorithm_external_analyses(
                    algorithm_id, sort_index, external_analysis_id
                );
            """
        # Statement by statement: ``executescript`` commits the transaction this
        # initialization opened, which would break the all-or-nothing upgrade.
        for statement in _ddl_statements(script):
            conn.execute(statement)
        if self._meta(conn, "algorithm_revision") is None:
            self._set_meta(conn, "algorithm_revision", "0")
        self._repair_missing_training_version_numbers(conn)

    def _repair_missing_training_version_numbers(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            """
            SELECT id, version_name, payload_json
            FROM algorithm_versions
            WHERE training_job_id IS NOT NULL
              AND TRIM(COALESCE(version_no, '')) = ''
            """
        ).fetchall()
        for row in rows:
            version_name = str(row["version_name"] or "").strip()
            if len(version_name) != 14 or not version_name.isdigit():
                continue
            payload = self._json_object(row["payload_json"])
            payload["version_no"] = version_name
            conn.execute(
                "UPDATE algorithm_versions SET version_no=?, payload_json=? WHERE id=?",
                (version_name, self._dumps(payload), str(row["id"])),
            )

    @staticmethod
    def _canonical_training_version(version: Mapping[str, Any]) -> dict:
        value = dict(version)
        version_no = str(value.get("version_no") or "").strip()
        version_name = str(value.get("version_name") or "").strip()
        training_job_id = str(
            value.get("task_id")
            or value.get("job_id")
            or value.get("training_job_id")
            or ""
        ).strip()
        if (
            not version_no
            and training_job_id
            and len(version_name) == 14
            and version_name.isdigit()
        ):
            value["version_no"] = version_name
        return value

    def _replace_all(
        self,
        conn: sqlite3.Connection,
        algorithms: Sequence[Mapping[str, Any]],
        *,
        allow_legacy_remote_fields: bool = False,
        preserved_legacy_remote_fields: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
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

        self._refuse_active_retirement(conn)
        existing_ids = {
            str(row["id"]) for row in conn.execute(
                "SELECT id FROM algorithms WHERE project_id=?", (self.project_id,),
            )
        }
        tombstones = conn.execute(
            "SELECT algorithm_id,version_id,external_algo_version_id "
            "FROM version_retirement_tombstones WHERE project_id=?", (self.project_id,),
        ).fetchall()
        validate_retirement_replacement(rows, existing_ids, tombstones)

        conn.execute("DELETE FROM algorithm_external_analyses")
        conn.execute("DELETE FROM algorithm_versions")
        conn.execute("DELETE FROM algorithms WHERE project_id=?", (self.project_id,))

        version_ids: set[str] = set()
        for index, item in enumerate(rows):
            algorithm_id = str(item["id"])
            versions = [
                self._canonical_training_version(v)
                for v in (item.get("versions") or [])
                if isinstance(v, Mapping)
            ]
            analyses = [dict(a) for a in (item.get("external_analyses") or []) if isinstance(a, Mapping)]
            payload = dict(item)
            payload.pop("versions", None)
            payload.pop("external_analyses", None)

            conn.execute(
                """INSERT INTO algorithms (
                    id, project_id, name, remark, industry, algorithm_type, current_version_id,
                    source_type, provider_type, external_product_id, external_product_code,
                    external_category_id, external_analysis_id, external_active, master_data_readonly,
                    external_last_synced_at, created_at, updated_at, sort_index, payload_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    algorithm_id,
                    self.project_id,
                    str(item.get("name") or ""),
                    str(item.get("remark") or ""),
                    str(item.get("industry") or ""),
                    str(item.get("algorithm_type") or ""),
                    self._nullable_text(item.get("current_version_id")),
                    self._nullable_text(item.get("source_type")),
                    self._nullable_text(item.get("provider_type")),
                    self._nullable_text(item.get("external_product_id")),
                    self._nullable_text(item.get("external_product_code")),
                    self._nullable_text(item.get("external_category_id")),
                    self._nullable_text(item.get("external_analysis_id")),
                    self._nullable_bool(item.get("external_active")),
                    self._nullable_bool(item.get("master_data_readonly")),
                    self._nullable_text(item.get("external_last_synced_at")),
                    self._nullable_text(item.get("created_at")),
                    self._nullable_text(item.get("updated_at")),
                    index,
                    self._dumps(payload),
                ),
            )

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
                if not allow_legacy_remote_fields:
                    current = dict((preserved_legacy_remote_fields or {}).get(version_id) or {})
                    for field in _LEGACY_REMOTE_VERSION_FIELDS:
                        value = current.get(field)
                        if value is None:
                            version.pop(field, None)
                        else:
                            version[field] = value
                conn.execute(
                    """INSERT INTO algorithm_versions (
                        id, algorithm_id, version_name, version_no, training_job_id, framework,
                        training_status, stored_path, model_name, artifact_verified, trainable,
                        external_analysis_id, external_algo_version_id, external_publish_status,
                        created_at, finished_at, sort_index, payload_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        version_id,
                        algorithm_id,
                        self._nullable_text(version.get("version_name")),
                        self._nullable_text(version.get("version_no")),
                        self._nullable_text(version.get("task_id") or version.get("job_id") or version.get("training_job_id")),
                        self._nullable_text(version.get("framework")),
                        self._nullable_text(version.get("training_status") or version.get("status")),
                        self._nullable_text(version.get("stored_path")),
                        self._nullable_text(version.get("model_name")),
                        self._nullable_bool(version.get("artifact_verified")),
                        self._nullable_bool(version.get("trainable")),
                        self._nullable_text(version.get("external_analysis_id")),
                        self._nullable_text(version.get("external_algo_version_id")),
                        self._nullable_text(version.get("external_publish_status")),
                        self._nullable_text(version.get("created_at")),
                        self._nullable_text(version.get("finished_at")),
                        version_index,
                        self._dumps(version),
                    ),
                )

            if not analyses:
                analysis_ids = [str(v) for v in (item.get("external_analysis_ids") or []) if str(v or "").strip()]
                analyses = [{"analysis_id": analysis_id} for analysis_id in analysis_ids]
            default_analysis_id = str(item.get("external_analysis_id") or "")
            seen_analysis_ids: set[str] = set()
            for analysis_index, analysis in enumerate(analyses):
                analysis_id = str(analysis.get("analysis_id") or analysis.get("analysisId") or "").strip()
                if not analysis_id or analysis_id in seen_analysis_ids:
                    continue
                seen_analysis_ids.add(analysis_id)
                compute_platform_ids = analysis.get("compute_platform_ids") or analysis.get("computePlatformIds") or []
                conn.execute(
                    """INSERT INTO algorithm_external_analyses (
                        algorithm_id, external_analysis_id, analysis_name, analysis_type,
                        is_default, active, compute_platform_ids_json, sort_index, payload_json
                    ) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        algorithm_id,
                        analysis_id,
                        self._nullable_text(analysis.get("analysis_name") or analysis.get("analysisName")),
                        self._nullable_text(analysis.get("analysis_type") or analysis.get("analysisType")),
                        1 if analysis_id == default_analysis_id else 0,
                        1 if self._analysis_is_active(analysis) else 0,
                        self._dumps(list(compute_platform_ids) if isinstance(compute_platform_ids, (list, tuple, set)) else []),
                        analysis_index,
                        self._dumps(analysis),
                    ),
                )

    def _version_from_row(self, row: sqlite3.Row) -> dict:
        value = self._json_object(row["payload_json"])
        value["id"] = row["id"]
        self._overlay_optional(value, row, (
            "version_name", "version_no", "framework", "training_status", "stored_path", "model_name",
            "artifact_verified", "trainable", "external_analysis_id", "external_algo_version_id",
            "external_publish_status", "created_at", "finished_at",
        ))
        if row["training_job_id"] and not value.get("task_id") and not value.get("job_id"):
            value["task_id"] = row["training_job_id"]
        return value

    @staticmethod
    def _analysis_is_active(analysis: Mapping[str, Any]) -> bool:
        # ChangLian contract is exact: only status=1 is enabled.
        # Missing/unknown status must fail closed.
        return str(analysis.get("status") or "").strip() == "1"

    @staticmethod
    def _trainable_analysis_ids(item: Mapping[str, Any], analyses: Sequence[sqlite3.Row]) -> list[str]:
        # A trainable analysis must be provable from persisted detail:
        # status=1 AND analysisType=1. Never trust a legacy ID list by itself.
        eligible: list[str] = []
        eligible_set: set[str] = set()
        for row in analyses:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            status = str(payload.get("status") or "").strip()
            analysis_type = str(
                payload.get("analysis_type")
                or payload.get("analysisType")
                or row["analysis_type"]
                or ""
            ).strip()
            analysis_id = str(row["external_analysis_id"] or "").strip()
            if status == "1" and analysis_type == "1" and analysis_id and analysis_id not in eligible_set:
                eligible_set.add(analysis_id)
                eligible.append(analysis_id)

        if "external_analysis_ids" in item:
            values = item.get("external_analysis_ids")
            if not isinstance(values, (list, tuple, set)):
                return []
            result: list[str] = []
            seen: set[str] = set()
            for value in values:
                analysis_id = str(value or "").strip()
                if analysis_id in eligible_set and analysis_id not in seen:
                    seen.add(analysis_id)
                    result.append(analysis_id)
            return result

        # Legacy objects without the canonical subset may still be recovered,
        # but only from strict persisted detail satisfying both official fields.
        return eligible

    def _analysis_from_row(self, row: sqlite3.Row) -> dict:
        value = self._json_object(row["payload_json"])
        value["analysis_id"] = row["external_analysis_id"]
        if row["analysis_name"] is not None:
            value["analysis_name"] = row["analysis_name"]
        if row["analysis_type"] is not None:
            value["analysis_type"] = row["analysis_type"]
        compute_platform_ids = self._json_list(row["compute_platform_ids_json"])
        if "compute_platform_ids" in value or compute_platform_ids:
            value["compute_platform_ids"] = compute_platform_ids
        if "active" in value or not bool(row["active"]):
            value["active"] = bool(row["active"])
        return value

    def _read_legacy_json(self) -> list[dict]:
        try:
            value = json.loads(self.json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise PlatformError(
                "ALGORITHM_STORE_INVALID",
                "算法资产文件无法读取，SQL 迁移已停止",
                str(error),
                "请先恢复有效的 algorithms.json；系统不会覆盖损坏的历史数据。",
                500,
            ) from error
        if not isinstance(value, list):
            raise PlatformError(
                "ALGORITHM_STORE_INVALID",
                "算法资产文件格式不正确，SQL 迁移已停止",
                "algorithms.json 根节点必须是数组。",
                "请恢复正确的历史算法文件后重试。",
                500,
            )
        return [dict(row) for row in value if isinstance(row, Mapping)]

    def _backup_legacy_json(self) -> None:
        if self.backup_path.exists() or not self.json_path.exists():
            return
        shutil.copy2(self.json_path, self.backup_path)

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _dumps(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

    @staticmethod
    def _json_object(value: Any) -> dict:
        try:
            decoded = json.loads(value or "{}")
        except (TypeError, json.JSONDecodeError):
            return {}
        return decoded if isinstance(decoded, dict) else {}

    @staticmethod
    def _json_list(value: Any) -> list:
        try:
            decoded = json.loads(value or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return decoded if isinstance(decoded, list) else []

    @staticmethod
    def _nullable_text(value: Any) -> str | None:
        if value in (None, ""):
            return None
        return str(value)

    @staticmethod
    def _nullable_bool(value: Any) -> int | None:
        if value is None:
            return None
        return 1 if bool(value) else 0

    @staticmethod
    def _overlay_optional(target: dict, row: sqlite3.Row, keys: Sequence[str]) -> None:
        for key in keys:
            value = row[key]
            if value is None:
                continue
            if key in {"external_active", "master_data_readonly", "artifact_verified", "trainable"}:
                target[key] = bool(value)
            else:
                target[key] = value

    @staticmethod
    def _meta(conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute("SELECT value FROM algorithm_store_meta WHERE key=?", (key,)).fetchone()
        return str(row[0]) if row is not None else None

    @staticmethod
    def _set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO algorithm_store_meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    @classmethod
    def _bump_revision(cls, conn: sqlite3.Connection) -> int:
        try:
            current = max(0, int(cls._meta(conn, "algorithm_revision") or 0))
        except (TypeError, ValueError):
            current = 0
        value = current + 1
        cls._set_meta(conn, "algorithm_revision", str(value))
        return value
