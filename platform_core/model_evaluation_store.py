"""Durable store for independent model evaluation runs.

Ownership: this store owns *independent evaluation runs* only. It never writes the
training report, the version record, the current-version pointer or the training
Test metrics - those stay with their existing owners. A version may therefore have
one training Test and any number of independent evaluation records, each with its
own ``evaluation_id``.

The table is created incrementally and non-destructively in its own SQLite file.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = 1

_DDL = (
    "CREATE TABLE IF NOT EXISTS model_evaluation_meta ("
    " name TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS model_evaluation_runs ("
    " evaluation_id TEXT PRIMARY KEY,"
    " batch_id TEXT NOT NULL,"
    " project_id TEXT NOT NULL,"
    " algorithm_id TEXT NOT NULL,"
    " version_id TEXT NOT NULL,"
    " task_id TEXT NOT NULL DEFAULT '',"
    " evaluation_name TEXT NOT NULL DEFAULT '',"
    " status TEXT NOT NULL,"
    " plan_digest TEXT NOT NULL,"
    " evaluation_key TEXT NOT NULL,"
    " model_sha256 TEXT NOT NULL,"
    " benchmark_scope_id TEXT NOT NULL,"
    " historical_independence TEXT NOT NULL DEFAULT '',"
    " protocol_json TEXT NOT NULL DEFAULT '{}',"
    " benchmark_scope_json TEXT NOT NULL DEFAULT '{}',"
    " metrics_json TEXT NOT NULL DEFAULT '{}',"
    " per_class_json TEXT NOT NULL DEFAULT '[]',"
    " evaluation_json TEXT NOT NULL DEFAULT '{}',"
    " result_ref TEXT NOT NULL DEFAULT '',"
    " error TEXT NOT NULL DEFAULT '',"
    " attempt INTEGER NOT NULL DEFAULT 0,"
    " created_at TEXT NOT NULL,"
    " started_at TEXT NOT NULL DEFAULT '',"
    " finished_at TEXT NOT NULL DEFAULT '')",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_model_evaluation_key"
    " ON model_evaluation_runs(project_id, algorithm_id, evaluation_key)",
    "CREATE INDEX IF NOT EXISTS ix_model_evaluation_scope"
    " ON model_evaluation_runs(project_id, algorithm_id, version_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_model_evaluation_batch"
    " ON model_evaluation_runs(project_id, batch_id)",
    # One row per submitted batch: it binds the caller's request identity to the
    # frozen plan, so a retried submit reuses the plan instead of freezing a new one.
    "CREATE TABLE IF NOT EXISTS model_evaluation_batches ("
    " batch_id TEXT PRIMARY KEY,"
    " project_id TEXT NOT NULL,"
    " algorithm_id TEXT NOT NULL,"
    " request_digest TEXT NOT NULL,"
    " plan_digest TEXT NOT NULL,"
    " created_at TEXT NOT NULL)",
)

STATUSES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")


class ModelEvaluationStore:
    def __init__(self, path: str | Path, *, clock):
        self.path = Path(path)
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _ensure(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for statement in _DDL:
                    connection.execute(statement)
                columns = {row[1] for row in connection.execute(
                    "PRAGMA table_info(model_evaluation_runs)").fetchall()}
                if "attempt" not in columns:
                    connection.execute(
                        "ALTER TABLE model_evaluation_runs ADD COLUMN attempt INTEGER NOT NULL DEFAULT 0"
                    )
                connection.execute(
                    "INSERT INTO model_evaluation_meta(name,value,updated_at) VALUES('schema',?,?)"
                    " ON CONFLICT(name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at",
                    (str(SCHEMA_VERSION), self._clock()),
                )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    @staticmethod
    def _public(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "evaluation_id": row["evaluation_id"],
            "batch_id": row["batch_id"],
            "project_id": row["project_id"],
            "algorithm_id": row["algorithm_id"],
            "version_id": row["version_id"],
            "task_id": row["task_id"],
            "evaluation_name": row["evaluation_name"],
            "status": row["status"],
            "attempt": int(row["attempt"] or 0),
            "plan_digest": row["plan_digest"],
            "model_sha256": row["model_sha256"],
            "benchmark_scope_id": row["benchmark_scope_id"],
            "historical_independence": row["historical_independence"],
            "protocol": json.loads(row["protocol_json"] or "{}"),
            "metrics": json.loads(row["metrics_json"] or "{}"),
            "per_class": json.loads(row["per_class_json"] or "[]"),
            "result_ref": row["result_ref"],
            "error": row["error"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    def create(self, record: Mapping[str, Any]) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "INSERT INTO model_evaluation_runs("
                    "evaluation_id,batch_id,project_id,algorithm_id,version_id,task_id,evaluation_name,"
                    "status,plan_digest,evaluation_key,model_sha256,benchmark_scope_id,historical_independence,"
                    "protocol_json,benchmark_scope_json,metrics_json,per_class_json,evaluation_json,result_ref,"
                    "error,created_at,started_at,finished_at,attempt) VALUES("
                    "?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        str(record["evaluation_id"]), str(record["batch_id"]), str(record["project_id"]),
                        str(record["algorithm_id"]), str(record["version_id"]), str(record.get("task_id") or ""),
                        str(record.get("evaluation_name") or ""), str(record.get("status") or "QUEUED"),
                        str(record["plan_digest"]), str(record["evaluation_key"]), str(record["model_sha256"]),
                        str(record["benchmark_scope_id"]), str(record.get("historical_independence") or ""),
                        json.dumps(record.get("protocol") or {}, ensure_ascii=False),
                        json.dumps(record.get("benchmark_scope") or {}, ensure_ascii=False),
                        json.dumps(record.get("metrics") or {}, ensure_ascii=False),
                        json.dumps(record.get("per_class") or [], ensure_ascii=False),
                        json.dumps(record.get("evaluation") or {}, ensure_ascii=False),
                        str(record.get("result_ref") or ""), str(record.get("error") or ""),
                        str(record.get("created_at") or self._clock()),
                        str(record.get("started_at") or ""), str(record.get("finished_at") or ""),
                        int(record.get("attempt") or 0),
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM model_evaluation_runs WHERE evaluation_id=?", (str(record["evaluation_id"]),),
                ).fetchone()
                connection.commit()
            except sqlite3.IntegrityError:
                connection.rollback()
                existing = self.find_by_key(
                    str(record["project_id"]), str(record["algorithm_id"]), str(record["evaluation_key"]),
                )
                if existing is None:
                    raise
                return existing
            except BaseException:
                connection.rollback()
                raise
        return self._public(row) or {}

    def find_by_key(self, project_id: str, algorithm_id: str, evaluation_key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM model_evaluation_runs"
                " WHERE project_id=? AND algorithm_id=? AND evaluation_key=?",
                (str(project_id), str(algorithm_id), str(evaluation_key)),
            ).fetchone()
        return self._public(row)

    def get(self, project_id: str, evaluation_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM model_evaluation_runs WHERE project_id=? AND evaluation_id=?",
                (str(project_id), str(evaluation_id)),
            ).fetchone()
        return self._public(row)

    def get_by_task(self, task_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM model_evaluation_runs WHERE task_id=?", (str(task_id),),
            ).fetchone()
        return self._public(row)

    def read_evaluation(self, project_id: str, evaluation_id: str) -> Mapping[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT evaluation_json FROM model_evaluation_runs WHERE project_id=? AND evaluation_id=?",
                (str(project_id), str(evaluation_id)),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["evaluation_json"] or "{}")

    def discard_unbound(self, evaluation_id: str, *, batch_id: str = "",
                        plan_digest: str = "") -> bool:
        """Remove a run that never acquired a Task (rolled-back admission).

        Only an unbound row may be discarded; a bound or terminal row is evidence and
        is never deleted here. When the caller proves the batch and plan identity, the
        delete is restricted to that exact row, so a concurrently accepted request can
        never be removed by another request's compensation.
        """
        clauses = ["evaluation_id=?", "task_id=''", "status='QUEUED'"]
        args: list[Any] = [str(evaluation_id)]
        if batch_id:
            clauses.append("batch_id=?")
            args.append(str(batch_id))
        if plan_digest:
            clauses.append("plan_digest=?")
            args.append(str(plan_digest))
        with closing(self._connect()) as connection:
            cursor = connection.execute(
                "DELETE FROM model_evaluation_runs WHERE " + " AND ".join(clauses), args,
            )
            return cursor.rowcount > 0

    def bind_task(self, evaluation_id: str, task_id: str) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                "UPDATE model_evaluation_runs SET task_id=? WHERE evaluation_id=?",
                (str(task_id), str(evaluation_id)),
            )

    def batch(self, project_id: str, batch_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM model_evaluation_batches WHERE project_id=? AND batch_id=?",
                (str(project_id), str(batch_id)),
            ).fetchone()
        if row is None:
            return None
        return {"batch_id": row["batch_id"], "project_id": row["project_id"],
                "algorithm_id": row["algorithm_id"], "request_digest": row["request_digest"],
                "plan_digest": row["plan_digest"], "created_at": row["created_at"]}

    def bind_batch(self, *, batch_id: str, project_id: str, algorithm_id: str,
                   request_digest: str, plan_digest: str, created_at: str) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                "INSERT OR IGNORE INTO model_evaluation_batches("
                "batch_id,project_id,algorithm_id,request_digest,plan_digest,created_at)"
                " VALUES(?,?,?,?,?,?)",
                (str(batch_id), str(project_id), str(algorithm_id),
                 str(request_digest), str(plan_digest), str(created_at)),
            )

    def list_batch(self, project_id: str, batch_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM model_evaluation_runs WHERE project_id=? AND batch_id=?"
                " ORDER BY version_id",
                (str(project_id), str(batch_id)),
            ).fetchall()
        return [self._public(row) for row in rows]

    def start(self, evaluation_id: str, *, task_id: str, attempt: int) -> bool:
        """Claim the run for one concrete Task attempt.

        Returns False when this task/attempt may not execute the run: another task
        already owns it, a newer attempt took over, or the run is already terminal.
        A caller that gets False must not materialize, infer or publish.
        """
        with closing(self._connect()) as connection:
            cursor = connection.execute(
                "UPDATE model_evaluation_runs SET status='RUNNING',started_at=?,error='',"
                "task_id=?,attempt=? WHERE evaluation_id=?"
                " AND status IN ('QUEUED','RUNNING') AND attempt<=?"
                " AND (task_id='' OR task_id=?)",
                (self._clock(), str(task_id), int(attempt), str(evaluation_id),
                 int(attempt), str(task_id)),
            )
            return cursor.rowcount > 0

    def finish(self, evaluation_id: str, *, task_id: str, attempt: int, status: str, **fields: Any) -> bool:
        """Publish a terminal state only for the owning task attempt.

        Returns False when the write was refused because another attempt already owns
        the row or because the row is already SUCCEEDED. Callers must treat False as
        "my result did not win", never as success.
        """
        if status not in STATUSES:
            raise ValueError("unknown evaluation status")
        payload = {
            "metrics": json.dumps(fields.get("metrics") or {}, ensure_ascii=False),
            "per_class": json.dumps(fields.get("per_class") or [], ensure_ascii=False),
            "evaluation": json.dumps(fields.get("evaluation") or {}, ensure_ascii=False),
            "result_ref": str(fields.get("result_ref") or ""),
            "error": str(fields.get("error") or "")[:2000],
            "historical_independence": str(fields.get("historical_independence") or ""),
        }
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT task_id, attempt, status FROM model_evaluation_runs WHERE evaluation_id=?",
                    (str(evaluation_id),),
                ).fetchone()
                if row is None:
                    connection.rollback()
                    return False
                if str(row["status"]) == "SUCCEEDED":
                    # Published evidence is immutable.
                    connection.rollback()
                    return False
                if str(row["task_id"] or "") and str(row["task_id"]) != str(task_id):
                    connection.rollback()
                    return False
                if int(row["attempt"] or 0) > int(attempt):
                    # A newer attempt already took over; a late writer cannot win.
                    connection.rollback()
                    return False
                connection.execute(
                    "UPDATE model_evaluation_runs SET status=?,metrics_json=?,per_class_json=?,"
                    "evaluation_json=?,result_ref=?,error=?,finished_at=?,attempt=?,task_id=?,"
                    "historical_independence=CASE WHEN ?='' THEN historical_independence ELSE ? END"
                    " WHERE evaluation_id=?",
                    (
                        status, payload["metrics"], payload["per_class"], payload["evaluation"],
                        payload["result_ref"], payload["error"], self._clock(), int(attempt),
                        str(task_id),
                        payload["historical_independence"], payload["historical_independence"],
                        str(evaluation_id),
                    ),
                )
                connection.commit()
                return True
            except BaseException:
                connection.rollback()
                raise

    def list(
        self, project_id: str, *, algorithm_id: str = "", version_id: str = "",
        statuses: Iterable[str] = (), query: str = "", limit: int = 20, offset: int = 0,
    ) -> dict[str, Any]:
        clauses = ["project_id = ?"]
        args: list[Any] = [str(project_id)]
        if algorithm_id:
            clauses.append("algorithm_id = ?")
            args.append(str(algorithm_id))
        if version_id:
            clauses.append("version_id = ?")
            args.append(str(version_id))
        wanted = [value for value in statuses if value in STATUSES]
        if wanted:
            clauses.append("status IN (" + ",".join("?" for _ in wanted) + ")")
            args.extend(wanted)
        wanted_query = str(query or "").strip()
        if wanted_query:
            # Bounded, escaped substring search over the recorded evaluation name.
            escaped = (wanted_query.replace("\\", "\\\\")
                       .replace("%", "\\%").replace("_", "\\_"))
            clauses.append("evaluation_name LIKE ? ESCAPE '\\'")
            args.append(f"%{escaped}%")
        where = " AND ".join(clauses)
        size = max(1, min(100, int(limit)))
        start = max(0, int(offset))
        with closing(self._connect()) as connection:
            total = int(connection.execute(
                f"SELECT COUNT(*) FROM model_evaluation_runs WHERE {where}", args,
            ).fetchone()[0])
            rows = connection.execute(
                f"SELECT * FROM model_evaluation_runs WHERE {where}"
                " ORDER BY created_at DESC, evaluation_id DESC LIMIT ? OFFSET ?",
                (*args, size, start),
            ).fetchall()
        return {"total": total, "items": [self._public(row) for row in rows],
                "has_next": start + len(rows) < total}
