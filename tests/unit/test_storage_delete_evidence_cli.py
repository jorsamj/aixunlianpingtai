import json
import sqlite3

from tools.storage_delete_evidence import main


def _source_db(data_dir):
    path = data_dir / "storage" / "storage_sources.sqlite3"
    path.parent.mkdir(parents=True)
    database = sqlite3.connect(path)
    database.execute(
        "CREATE TABLE storage_sources ("
        "id TEXT PRIMARY KEY,name TEXT,type TEXT,config_json TEXT,secret_ref TEXT,"
        "enabled INTEGER,is_default INTEGER,health_status TEXT,health_message TEXT,"
        "last_checked_at TEXT,created_at TEXT,updated_at TEXT,runtime_revision INTEGER)"
    )
    database.execute(
        "INSERT INTO storage_sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("src-a", "source", "local", "{}", "", 1, 0, "UNKNOWN", "", "", "", "", 1),
    )
    database.commit()
    database.close()


def test_storage_delete_evidence_cli_is_read_only(tmp_path, capsys):
    data_dir = tmp_path / "data"
    _source_db(data_dir)
    (data_dir / "projects" / "p1").mkdir(parents=True)
    output = tmp_path / "evidence.json"
    code = main([
        "--data-dir", str(data_dir),
        "--source-id", "src-a",
        "--output", str(output),
    ])
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["material_references"] == 0
    assert report["artifact_references"] == 0
    assert report["publication_references"] == 0
    assert report["physical_retirement"] == "NOT_CHECKED"
    assert report["delete_allowed"] is True
    assert capsys.readouterr().out == ""
