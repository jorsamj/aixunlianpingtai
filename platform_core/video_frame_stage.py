"""Durable frame metadata inside the existing video task artifact directory."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


MANIFEST_REF = "frame-manifest.sqlite3"


def import_task_id(project_id: str, video_task_id: str) -> str:
    return 'video-import-' + hashlib.sha256(f'{project_id}:{video_task_id}'.encode()).hexdigest()[:38]


def publish_manifest(path: Path, frames, *, check_execution) -> str:
    rows = [(frame.source_frame_index, round(frame.timestamp_seconds, 6), Path(frame.path).name,
             frame.sha256, frame.size_bytes) for frame in frames]
    revision = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    fd, name = tempfile.mkstemp(prefix="frame-manifest-", suffix=".sqlite3", dir=path.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        with closing(sqlite3.connect(temporary)) as database:
            with database:
                database.execute("CREATE TABLE manifest (revision TEXT NOT NULL)")
                database.execute("INSERT INTO manifest VALUES (?)", (revision,))
                database.execute("""CREATE TABLE frames (
                    frame_index INTEGER PRIMARY KEY, frame_time_seconds REAL NOT NULL, name TEXT NOT NULL,
                    sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL)""")
                database.executemany("INSERT INTO frames VALUES (?,?,?,?,?)", rows)
                database.execute("""CREATE TABLE receipts (
                    frame_index INTEGER PRIMARY KEY, status TEXT NOT NULL,
                    material_id TEXT, error TEXT NOT NULL)""")
        check_execution()
        os.replace(temporary, path)
        return revision
    finally:
        temporary.unlink(missing_ok=True)


def _connect(path: Path, revision: str):
    if path.is_symlink() or not path.is_file():
        raise ValueError("frame manifest is unavailable")
    database = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        stored = database.execute("SELECT revision FROM manifest").fetchone()
        if not stored or stored[0] != revision:
            raise ValueError("frame manifest revision has changed")
        database.row_factory = sqlite3.Row
        return database
    except Exception:
        database.close()
        raise


def read_page(path: Path, revision: str, *, offset: int, limit: int) -> tuple[list[dict], int]:
    with closing(_connect(path, revision)) as database:
        total = database.execute("SELECT COUNT(*) FROM frames").fetchone()[0]
        has_receipts = database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone()
        columns = "frames.*, receipts.status, receipts.material_id, receipts.error" if has_receipts else "frames.*"
        join = "LEFT JOIN receipts USING(frame_index)" if has_receipts else ""
        rows = database.execute(f"SELECT {columns} FROM frames {join} ORDER BY frame_index LIMIT ? OFFSET ?", (limit, offset))
        return [dict(row) for row in rows], total


def read_frame(path: Path, revision: str, index: int) -> dict | None:
    with closing(_connect(path, revision)) as database:
        row = database.execute("SELECT * FROM frames WHERE frame_index=?", (index,)).fetchone()
        return dict(row) if row is not None else None


def record_ingestion(path: Path, revision: str, index: int, status: str, material_id: str, error: str = ''):
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as database:
        with database:
            if database.execute('SELECT revision FROM manifest').fetchone() != (revision,):
                raise ValueError('frame manifest revision has changed')
            database.execute("""CREATE TABLE IF NOT EXISTS receipts (
                frame_index INTEGER PRIMARY KEY, status TEXT NOT NULL, material_id TEXT, error TEXT NOT NULL)""")
            database.execute("""INSERT INTO receipts VALUES (?,?,?,?)
                ON CONFLICT(frame_index) DO UPDATE SET status=excluded.status, material_id=excluded.material_id, error=excluded.error
                WHERE receipts.status != 'IMPORTED'""", (index, status, material_id, error))
