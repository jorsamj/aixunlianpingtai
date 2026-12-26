import sqlite3

from platform_core.algorithm_cutover import _cleanup_domain_pending


def _db(path, rows=0):
    with sqlite3.connect(path) as database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS external_algorithm_cleanup "
            "(operation_id TEXT PRIMARY KEY)"
        )
        database.executemany(
            "INSERT INTO external_algorithm_cleanup VALUES (?)",
            [(f"op-{index}",) for index in range(rows)],
        )


def test_cleanup_receipts_block_cutover_after_capability_enablement(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    path = project / "algorithms.sqlite3"
    _db(path, rows=1)
    pending, detail = _cleanup_domain_pending(path)
    assert pending is True
    assert "cleanup_receipts=1" in detail


def test_empty_cleanup_ledger_does_not_block_cutover(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    path = project / "algorithms.sqlite3"
    _db(path, rows=0)
    pending, detail = _cleanup_domain_pending(path)
    assert pending is False
    assert detail == ""
