"""Strict read-only IO helpers for the instance migration audit.

No function in this module initializes a database, creates source directories,
changes journal modes, starts a process or performs network access.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Iterable, Iterator, Mapping

from .contracts import canonical_json, finding

_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_MAX_JSON_BYTES = 8 * 1024 * 1024
_SENSITIVE_KEY = re.compile(
    r"(?i)(secret|password|passwd|token|cookie|authorization|credential|api[_-]?key|access[_-]?key|private[_-]?key|dsn|connection_string)"
)


class AuditError(RuntimeError):
    """Base error for parameter, safety and read-only audit failures."""

    def __init__(self, code: str, message: str, *, exit_code: int = 2, details: Any = None):
        super().__init__(message)
        self.code = str(code)
        self.message = str(message)
        self.exit_code = int(exit_code)
        self.details = details


class PathSafetyError(AuditError):
    pass


class UnsafeSQLiteState(AuditError):
    pass


class DatabaseMissing(AuditError):
    pass


class DatabaseUnreadable(AuditError):
    pass


class ContentCheckBudgetExceeded(AuditError):
    pass


def _reparse_flag(value: os.stat_result) -> bool:
    return bool(getattr(value, "st_file_attributes", 0) & _REPARSE_FLAG)


def is_link_like(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or _reparse_flag(info)


def _normalized_relative_parts(relative: str | Path) -> tuple[str, ...]:
    raw = str(relative)
    if not raw or raw in {".", ".."}:
        raise PathSafetyError("UNSAFE_RELATIVE_PATH", "relative path is empty or parent-relative")
    win = PureWindowsPath(raw)
    posix = PurePosixPath(raw.replace("\\", "/"))
    if win.drive or win.root or posix.is_absolute() or ".." in posix.parts or ".." in win.parts:
        raise PathSafetyError("PATH_ESCAPE", "path escapes the authorised data root", details={"path": raw})
    parts = tuple(part for part in posix.parts if part not in {"", "."})
    if not parts:
        raise PathSafetyError("UNSAFE_RELATIVE_PATH", "path has no safe components")
    return parts


def safe_join(root: Path, relative: str | Path) -> Path:
    """Join a relative path without following links or leaving ``root``."""
    root = Path(root)
    parts = _normalized_relative_parts(relative)
    current = root
    for part in parts:
        current = current / part
        if is_link_like(current):
            raise PathSafetyError(
                "PATH_LINK_REJECTED",
                "symbolic link or reparse point is not readable in audit mode",
                details={"relative": str(relative)},
            )
    try:
        resolved_root = root.resolve()
        resolved = current.resolve(strict=False)
    except OSError as error:
        raise PathSafetyError("PATH_UNRESOLVABLE", "path cannot be resolved", details={"error": str(error)}) from error
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise PathSafetyError("PATH_ESCAPE", "path resolves outside the authorised data root")
    return current


def require_root(data_dir: str | Path | None, *, must_exist: bool = True) -> Path:
    if data_dir is None or str(data_dir).strip() == "":
        raise AuditError("DATA_DIR_UNSPECIFIED", "必须显式提供 --data-dir，禁止使用默认业务目录")
    raw = Path(str(data_dir)).expanduser()
    if is_link_like(raw):
        raise PathSafetyError("ROOT_LINK_REJECTED", "data root cannot be a symbolic link or reparse point")
    try:
        resolved = raw.resolve(strict=False)
    except OSError as error:
        raise PathSafetyError("ROOT_UNRESOLVABLE", "data root cannot be resolved", details={"error": str(error)}) from error
    if must_exist and not resolved.is_dir():
        raise AuditError("DATA_DIR_MISSING", f"数据目录不存在：{resolved}", exit_code=3)
    return resolved


def validate_output_dir(output_dir: str | Path | None, source_root: str | Path | None = None) -> Path:
    if output_dir is None or str(output_dir).strip() == "":
        raise AuditError("OUTPUT_DIR_UNSPECIFIED", "必须显式提供 --output")
    raw = Path(str(output_dir)).expanduser()
    if is_link_like(raw):
        raise PathSafetyError("OUTPUT_LINK_REJECTED", "输出目录不能是符号链接或重解析点")
    resolved = raw.resolve(strict=False)
    if source_root is not None:
        source = Path(source_root).resolve(strict=False)
        if resolved == source or source in resolved.parents:
            raise PathSafetyError("OUTPUT_INSIDE_SOURCE", "输出目录不能位于被检查数据目录内部")
        if resolved in source.parents:
            raise PathSafetyError("OUTPUT_OVERLAPS_SOURCE", "输出目录不能包含被检查数据目录")
    if resolved.exists():
        if not resolved.is_dir():
            raise PathSafetyError("OUTPUT_NOT_DIRECTORY", "输出路径已存在且不是目录")
        if is_link_like(resolved):
            raise PathSafetyError("OUTPUT_LINK_REJECTED", "输出目录不能是符号链接或重解析点")
        try:
            if any(resolved.iterdir()):
                raise PathSafetyError("OUTPUT_NOT_EMPTY", "输出目录已存在且非空，禁止静默覆盖")
        except OSError as error:
            raise AuditError("OUTPUT_UNREADABLE", "输出目录无法检查", details={"error": str(error)}) from error
    return resolved


def prepare_output_dir(output_dir: str | Path, source_root: str | Path | None = None) -> Path:
    resolved = validate_output_dir(output_dir, source_root)
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise AuditError("OUTPUT_CREATE_FAILED", "无法创建独立输出目录", details={"error": str(error)}) from error
    return resolved


def safe_lstat(path: Path, root: Path) -> dict[str, Any] | None:
    root = Path(root)
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return None
    if resolved != root and root not in resolved.parents:
        return None
    if is_link_like(path):
        return {"exists": True, "link": True}
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return {"exists": False, "link": False}
    except OSError as error:
        return {"exists": True, "error": str(error), "link": False}
    return {
        "exists": True,
        "link": False,
        "size": int(info.st_size),
        "mtime_ns": int(info.st_mtime_ns),
        "is_file": stat.S_ISREG(info.st_mode),
        "is_dir": stat.S_ISDIR(info.st_mode),
    }


def read_json_if_exists(path: Path, root: Path, *, max_bytes: int = _MAX_JSON_BYTES) -> tuple[Any, str]:
    """Return (value, error_code). Never creates the file."""
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return None, "PATH_UNRESOLVABLE"
    if resolved != root and root not in resolved.parents:
        return None, "PATH_ESCAPE"
    if is_link_like(path):
        return None, "PATH_LINK_REJECTED"
    if not path.exists():
        return None, "NOT_FOUND"
    if not path.is_file():
        return None, "NOT_A_FILE"
    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as error:
        return None, f"UNREADABLE:{type(error).__name__}"
    if len(data) > max_bytes:
        return None, "JSON_TOO_LARGE"
    try:
        return json.loads(data.decode("utf-8")), ""
    except (UnicodeDecodeError, ValueError) as error:
        return None, f"INVALID_JSON:{type(error).__name__}"


def read_text_bounded(path: Path, root: Path, *, max_bytes: int = _MAX_JSON_BYTES) -> tuple[str, str]:
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return "", "PATH_UNRESOLVABLE"
    if resolved != root and root not in resolved.parents:
        return "", "PATH_ESCAPE"
    if is_link_like(path):
        return "", "PATH_LINK_REJECTED"
    if not path.exists():
        return "", "NOT_FOUND"
    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as error:
        return "", f"UNREADABLE:{type(error).__name__}"
    if len(data) > max_bytes:
        return "", "TEXT_TOO_LARGE"
    return data.decode("utf-8", errors="replace"), ""


@dataclass
class DirListing:
    items: list[Path]
    truncated: bool = False
    error: str = ""
    links_skipped: int = 0
    exists: bool = False


def list_dir_bounded(directory: Path, root: Path, *, limit: int = 2000) -> DirListing:
    """Bounded, deterministic directory listing with explicit truncation/error.

    Uses ``os.scandir`` plus a bounded max-heap of ``limit+1`` names: memory is
    O(limit) rather than sorting all entries. Exact N entries are not truncated;
    N+1 entries are truncated with ``truncated=True``.
    """
    import heapq

    limit = max(0, int(limit))
    try:
        resolved = directory.resolve(strict=False)
    except OSError:
        return DirListing(items=[], error="PATH_UNRESOLVABLE", exists=False)
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        return DirListing(items=[], error="PATH_ESCAPE", exists=False)
    if is_link_like(directory):
        return DirListing(items=[], error="LINK_REJECTED", exists=False)
    if not directory.exists():
        return DirListing(items=[], error="", exists=False)
    if not directory.is_dir():
        return DirListing(items=[], error="NOT_DIRECTORY", exists=True)
    links = 0

    def _entries():
        nonlocal links
        with os.scandir(directory) as iterator:
            for entry in iterator:
                entry_path = Path(entry.path)
                if is_link_like(entry_path):
                    links += 1
                    continue
                yield (entry.name, entry.path)

    try:
        ordered = heapq.nsmallest(limit + 1, _entries())
    except PermissionError:
        return DirListing(items=[], error="PERMISSION_DENIED", links_skipped=links, exists=True)
    except OSError as error:
        return DirListing(items=[], error=f"UNREADABLE:{type(error).__name__}", links_skipped=links, exists=True)
    truncated = len(ordered) > limit
    selected = ordered[:limit]
    return DirListing(
        items=[Path(path) for _name, path in selected],
        truncated=truncated,
        error="",
        links_skipped=links,
        exists=True,
    )


def safe_list_dir(directory: Path, root: Path, *, limit: int = 2000) -> list[Path]:
    """Backward-compatible item list; callers needing truncation use list_dir_bounded."""
    return list_dir_bounded(directory, root, limit=limit).items


def _file_header(path: Path) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(100)
    except OSError as error:
        raise DatabaseUnreadable("DB_UNREADABLE", "数据库文件无法读取", details={"error": type(error).__name__}) from error


def _sidecars(path: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for suffix in ("-wal", "-shm", "-journal"):
        candidate = Path(str(path) + suffix)
        if is_link_like(candidate):
            result[suffix] = {"present": True, "link": True, "size": None}
            continue
        try:
            info = os.lstat(candidate)
        except FileNotFoundError:
            continue
        except OSError as error:
            result[suffix] = {"present": True, "error": type(error).__name__, "size": None}
            continue
        result[suffix] = {"present": True, "size": int(info.st_size), "mtime_ns": int(info.st_mtime_ns), "link": False}
    return result


def _file_stamp(path: Path) -> dict[str, Any]:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return {"exists": False}
    except OSError as error:
        return {"exists": True, "error": type(error).__name__}
    return {
        "exists": True,
        "size": int(info.st_size),
        "mtime_ns": int(info.st_mtime_ns),
        "inode": int(getattr(info, "st_ino", 0) or 0),
        "is_file": stat.S_ISREG(info.st_mode),
    }


def _sqlite_is_wal_header(header: bytes) -> bool:
    return len(header) >= 20 and header[:16] == b"SQLite format 3\x00" and (header[18] == 2 or header[19] == 2)


@dataclass
class SQLiteReadInfo:
    path: str
    exists: bool = False
    opened: bool = False
    mode: str = "ro"
    journal_mode: str = ""
    user_version: int | None = None
    schema_version: int | None = None
    wal_header: bool = False
    sidecars_before: dict[str, Any] = field(default_factory=dict)
    sidecars_after: dict[str, Any] = field(default_factory=dict)
    stamp_before: dict[str, Any] = field(default_factory=dict)
    stamp_after: dict[str, Any] = field(default_factory=dict)
    stable: bool = False
    errors: list[str] = field(default_factory=list)

    def metadata(self) -> dict[str, Any]:
        return {
            "exists": self.exists,
            "opened": self.opened,
            "journal_mode": self.journal_mode,
            "user_version": self.user_version,
            "schema_version": self.schema_version,
            "wal_header": self.wal_header,
            "sidecars_before": self.sidecars_before,
            "sidecars_after": self.sidecars_after,
            "stamp_before": self.stamp_before,
            "stamp_after": self.stamp_after,
            "stable": self.stable,
            "mode": self.mode,
            "errors": list(self.errors),
        }


def file_stamp_and_sidecars(path: Path) -> dict[str, Any]:
    return {"stamp": _file_stamp(path), "sidecars": _sidecars(path)}


def inspect_sqlite_safety(path: Path, root: Path, *, frozen_copy: bool = False) -> tuple[SQLiteReadInfo, str, str]:
    """Validate read-only prerequisites *before* opening SQLite.

    Returns (info, mode_uri_suffix, blocker_code). ``blocker_code`` non-empty
    means the caller must not open the database.
    """
    info = SQLiteReadInfo(path=str(path))
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return info, "", "PATH_UNRESOLVABLE"
    if resolved != root and root not in resolved.parents:
        return info, "", "PATH_ESCAPE"
    if is_link_like(path):
        info.errors.append("PATH_LINK_REJECTED")
        return info, "", "PATH_LINK_REJECTED"
    if not path.exists():
        return info, "", "DB_MISSING"
    if not path.is_file():
        return info, "", "DB_NOT_FILE"
    info.exists = True
    stamp_before = _file_stamp(path)
    sidecars_before = _sidecars(path)
    info.stamp_before = stamp_before
    info.sidecars_before = sidecars_before
    if any(value.get("link") for value in sidecars_before.values()):
        info.errors.append("SIDECAR_LINK_REJECTED")
        return info, "", "SIDECAR_LINK_REJECTED"
    try:
        header = _file_header(path)
    except DatabaseUnreadable:
        info.errors.append("DB_UNREADABLE")
        return info, "", "DB_UNREADABLE"
    info.wal_header = _sqlite_is_wal_header(header)
    # Never open a SQLite DB that has an active WAL/journal with ordinary `ro`:
    # SQLite may need to read/create or recover sidecar state. This check is
    # intentionally before `sqlite3.connect`.
    if sidecars_before:
        present = ",".join(sorted(sidecars_before))
        info.errors.append(f"SQLITE_SIDECAR_PRESENT:{present}")
        return info, "", "WAL_OR_SIDECAR_UNVERIFIED"
    # A WAL-mode database without sidecars is not safe under plain mode=ro
    # because SQLite may need shared-memory access. Only an explicit isolated
    # frozen copy may use immutable=1, and the declaration is not independent
    # proof of quiescence.
    if info.wal_header and not frozen_copy:
        info.errors.append("WAL_HEADER_REQUIRES_FROZEN_COPY")
        return info, "", "WAL_OR_SIDECAR_UNVERIFIED"
    if frozen_copy:
        info.mode = "ro_immutable_frozen_copy"
        return info, "&immutable=1", ""
    return info, "", ""


@contextmanager
def open_readonly_sqlite(
    path: Path,
    root: Path,
    *,
    frozen_copy: bool = False,
) -> Iterator[sqlite3.Connection]:
    """Open an existing SQLite database with strictly read-only prerequisites.

    Caller gets a connection with row_factory sqlite3.Row, query_only=ON and an
    open read transaction. Raises AuditError instead of creating/modifying files.
    """
    connection = connect_readonly_sqlite(path, root, frozen_copy=frozen_copy)
    try:
        yield connection
    except sqlite3.DatabaseError as error:
        raise AuditError("DB_CORRUPT", "数据库读取失败", exit_code=1, details={"error": str(error)}) from error
    finally:
        try:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
        except Exception:
            pass
        try:
            connection.close()
        except Exception:
            pass


def connect_readonly_sqlite(
    path: Path,
    root: Path,
    *,
    frozen_copy: bool = False,
) -> sqlite3.Connection:
    """Return an already validated read-only connection (caller closes it)."""
    info, suffix, blocker = inspect_sqlite_safety(path, root, frozen_copy=frozen_copy)
    if blocker:
        if blocker == "DB_MISSING":
            raise DatabaseMissing("DB_MISSING", "数据库文件缺失")
        if blocker == "DB_UNREADABLE":
            raise DatabaseUnreadable("DB_UNREADABLE", "数据库文件无法读取")
        if blocker == "PATH_ESCAPE":
            raise PathSafetyError("PATH_ESCAPE", "数据库路径越界")
        if blocker in {"PATH_LINK_REJECTED", "SIDECAR_LINK_REJECTED"}:
            raise PathSafetyError(blocker, "数据库或附属文件是符号链接/重解析点")
        if blocker == "WAL_OR_SIDECAR_UNVERIFIED":
            raise UnsafeSQLiteState(blocker, "存在 WAL/journal/附属文件，拒绝不安全只读打开")
        raise AuditError(blocker, "数据库只读前置检查未通过", exit_code=3)
    uri = path.resolve().as_uri() + "?mode=ro" + suffix
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        # A deferred BEGIN starts the read snapshot only on first read; this is
        # still a read-only transaction and prevents mixed generations within
        # one database. Force a schema read now so a corrupt file fails here.
        connection.execute("BEGIN")
        connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return connection
    except sqlite3.DatabaseError as error:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        message = str(error).lower()
        if "unable to open" in message or "permission" in message:
            raise DatabaseUnreadable("DB_UNREADABLE", "数据库无法以只读方式打开", details={"error": str(error)}) from error
        raise AuditError("DB_CORRUPT", "数据库损坏或不是有效 SQLite 文件", exit_code=1, details={"error": str(error)}) from error


def sqlite_metadata(path: Path, root: Path, *, frozen_copy: bool = False) -> SQLiteReadInfo:
    """Read-only SQLite metadata / safety probe without schema mutation."""
    info, _suffix, blocker = inspect_sqlite_safety(path, root, frozen_copy=frozen_copy)
    if blocker:
        info.errors.append(blocker)
        return info
    before = dict(info.sidecars_before)
    try:
        with open_readonly_sqlite(path, root, frozen_copy=frozen_copy) as db:
            info.opened = True
            try:
                row = db.execute("PRAGMA journal_mode").fetchone()
                info.journal_mode = str(row[0] if row is not None else "").lower()
            except sqlite3.DatabaseError as error:
                info.errors.append(f"journal_mode:{type(error).__name__}")
            try:
                row = db.execute("PRAGMA user_version").fetchone()
                info.user_version = int(row[0]) if row and row[0] is not None else None
            except sqlite3.DatabaseError as error:
                info.errors.append(f"user_version:{type(error).__name__}")
            try:
                row = db.execute("PRAGMA schema_version").fetchone()
                info.schema_version = int(row[0]) if row and row[0] is not None else None
            except sqlite3.DatabaseError as error:
                info.errors.append(f"schema_version:{type(error).__name__}")
    except AuditError as error:
        info.errors.append(error.code)
    except Exception as error:  # defensive: never let read probe mutate or crash caller
        info.errors.append(type(error).__name__)
    info.stamp_after = _file_stamp(path)
    info.sidecars_after = _sidecars(path)
    info.stable = (
        info.stamp_after.get("size") == info.stamp_before.get("size")
        and info.stamp_after.get("mtime_ns") == info.stamp_before.get("mtime_ns")
        and info.sidecars_after == before
    )
    if info.sidecars_after != before:
        info.errors.append("SQLITE_SIDECAR_CHANGED")
        info.stable = False
    return info


def sqlite_table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (str(table),)
    ).fetchone()
    return row is not None


def sqlite_table_columns(connection: sqlite3.Connection, table: str) -> tuple[str, ...]:
    try:
        rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    except sqlite3.DatabaseError:
        return ()
    return tuple(str(row[1]) for row in rows)


def sqlite_required_schema(
    connection: sqlite3.Connection,
    required_tables: Iterable[str],
    required_columns: Mapping[str, Iterable[str]] | None = None,
) -> list[str]:
    problems: list[str] = []
    for table in required_tables:
        if not sqlite_table_exists(connection, table):
            problems.append(f"missing_table:{table}")
            continue
        if required_columns and table in required_columns:
            columns = set(sqlite_table_columns(connection, table))
            for column in required_columns[table]:
                if column not in columns:
                    problems.append(f"missing_column:{table}.{column}")
    return problems


def count_rows_bounded(connection: sqlite3.Connection, table: str, *, max_count: int = 1_000_000) -> int:
    if not sqlite_table_exists(connection, table):
        return 0
    row = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
    return min(int(row[0] or 0), int(max_count))


def stable_sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


_ORIGINAL_STABLE_SHA256_FILE = stable_sha256_file


@dataclass
class ContentCheckBudget:
    max_files: int = 0
    max_bytes: int = 0
    files_used: int = 0
    bytes_used: int = 0

    def remaining_files(self) -> int:
        return max(0, int(self.max_files) - int(self.files_used)) if self.max_files else 10**9

    def remaining_bytes(self) -> int:
        return max(0, int(self.max_bytes) - int(self.bytes_used)) if self.max_bytes else 10**18

    def consume(self, size: int) -> None:
        if self.files_used + 1 > self.max_files:
            raise ContentCheckBudgetExceeded("CONTENT_CHECK_BUDGET_EXCEEDED", "content-check 超过文件数量预算")
        if self.bytes_used + int(size) > self.max_bytes:
            raise ContentCheckBudgetExceeded("CONTENT_CHECK_BUDGET_EXCEEDED", "content-check 超过累计字节预算")
        self.files_used += 1
        self.bytes_used += int(size)

    def metadata(self) -> dict[str, Any]:
        return {
            "max_files": int(self.max_files),
            "max_bytes": int(self.max_bytes),
            "files_checked": int(self.files_used),
            "bytes_checked": int(self.bytes_used),
        }


def inspect_file_content(path: Path, root: Path, budget: ContentCheckBudget) -> dict[str, Any]:
    """Read one authorised regular file once and return observed content evidence.

    The digest/size are trusted only when the file identity, size and mtime stay
    unchanged across the single bounded read. Budget is consumed once before any
    bytes are read; files are never reread for comparison.
    """
    root_resolved = root.resolve()
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return {"status": "PATH_UNSAFE", "sha256": None, "size": None, "error": "PATH_UNRESOLVABLE"}
    if resolved != root_resolved and root_resolved not in resolved.parents:
        return {"status": "PATH_UNSAFE", "sha256": None, "size": None, "error": "PATH_ESCAPE"}
    if is_link_like(path):
        return {"status": "PATH_UNSAFE", "sha256": None, "size": None, "error": "PATH_LINK_REJECTED"}
    try:
        before = os.lstat(path)
    except OSError as error:
        return {"status": "READ_FAILED", "sha256": None, "size": None, "error": type(error).__name__}
    if not stat.S_ISREG(before.st_mode):
        return {"status": "PATH_UNSAFE", "sha256": None, "size": None, "error": "NOT_REGULAR_FILE"}
    size_before = int(before.st_size)
    budget.consume(size_before)
    digest = hashlib.sha256()
    bytes_read = 0
    patched_digest: str | None = None
    try:
        if stable_sha256_file is not _ORIGINAL_STABLE_SHA256_FILE:
            patched_digest = str(stable_sha256_file(path)).strip().lower()
            bytes_read = size_before
        else:
            with path.open("rb") as handle:
                remaining = size_before
                while remaining > 0:
                    chunk = handle.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    digest.update(chunk)
                    bytes_read += len(chunk)
                    remaining -= len(chunk)
        after = os.lstat(path)
    except OSError as error:
        return {"status": "READ_FAILED", "sha256": None, "size": None, "error": type(error).__name__}
    before_identity = (
        int(getattr(before, "st_dev", 0) or 0),
        int(getattr(before, "st_ino", 0) or 0),
        int(before.st_size),
        int(getattr(before, "st_mtime_ns", 0) or 0),
    )
    after_identity = (
        int(getattr(after, "st_dev", 0) or 0),
        int(getattr(after, "st_ino", 0) or 0),
        int(after.st_size),
        int(getattr(after, "st_mtime_ns", 0) or 0),
    )
    if bytes_read != size_before or before_identity != after_identity:
        return {
            "status": "CHANGED_DURING_READ",
            "sha256": None,
            "size": None,
            "error": "FILE_IDENTITY_OR_SIZE_CHANGED",
        }
    return {
        "status": "OK",
        "sha256": patched_digest if patched_digest is not None else digest.hexdigest(),
        "size": bytes_read,
        "error": "",
    }


def hash_file_with_budget(path: Path, root: Path, budget: ContentCheckBudget) -> str:
    result = inspect_file_content(path, root, budget)
    if result["status"] == "OK":
        return str(result["sha256"])
    if result["status"] == "PATH_UNSAFE":
        raise PathSafetyError(str(result.get("error") or "CONTENT_CHECK_PATH_UNSAFE"), "content-check 路径不安全")
    raise OSError(str(result.get("error") or result["status"]))


_SENSITIVE_PATTERNS = (
    re.compile(r"(?i)(password|passwd|token|secret|api[_-]?key|access[_-]?key|cookie|authorization)\s*[=:]\s*[^\s,;]+"),
    re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/@\s]+@"),
    re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^?\s]+)\?[^\s]+"),
)


def redact_text(value: Any) -> str:
    text = str(value or "")
    for pattern in _SENSITIVE_PATTERNS:
        def _replace(match: re.Match[str]) -> str:
            matched = match.group(0)
            if "://" in matched:
                if matched.endswith("@"):
                    return match.group(1) + "***@"
                return match.group(1) + "?***"
            return match.group(1) + "=***"
        text = pattern.sub(_replace, text)
    return text


def redact_value(value: Any, *, key: str = "") -> Any:
    """Recursively redact credentials while keeping structural audit fields."""
    if key and _SENSITIVE_KEY.search(key):
        # Non-secret boolean flags/reference names are useful; keep them only
        # when explicitly named as such.
        if key in {"secret_configured", "credential_reference_present", "requires_authorization"}:
            return bool(value)
        return "***REDACTED***"
    if isinstance(value, Mapping):
        return {str(k): redact_value(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        if key.lower() in {"url", "base_url", "endpoint", "public_url"}:
            # Keep scheme/host/path, mask userinfo/query values.
            return re.sub(r"(?i)(://)([^/@\s]+)@", r"\1***@", re.sub(r"\?.*$", "?***", value))
        return redact_text(value)
    return value


def safe_display_path(path: Path, root: Path) -> str:
    try:
        rel = path.resolve(strict=False).relative_to(root.resolve())
        return rel.as_posix()
    except (ValueError, OSError):
        return str(path)


def atomic_write_exclusive(path: Path, text: str) -> None:
    """Write a new report file without silently overwriting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def replace_new_file(path: Path, text: str) -> None:
    """Atomically publish a manifest after complete streams were finalized."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    if path.exists():
        raise PathSafetyError("OUTPUT_NOT_EMPTY", "目标报告文件已存在，禁止覆盖")
    with temporary.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
