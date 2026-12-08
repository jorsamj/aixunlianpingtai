"""No production services or PyTorch required to verify discovery safety."""

from __future__ import annotations

import tempfile
import unittest
import importlib.util
import os
from pathlib import Path

_SOURCE = Path(__file__).resolve().parents[2] / "platform_core" / "mother_model_inventory.py"
_SPEC = importlib.util.spec_from_file_location("mother_model_inventory_isolated", _SOURCE)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
AgentMotherModelInventory = _MODULE.AgentMotherModelInventory
project_node_inventory = _MODULE.project_node_inventory
scan_mother_models = _MODULE.scan_mother_models


class MotherModelInventoryTests(unittest.TestCase):
    def test_no_roots_means_no_implicit_machine_scan(self):
        inventory = scan_mother_models([""])
        self.assertEqual(inventory["status"], "NOT_CONFIGURED")
        self.assertEqual(inventory["scanned_dirs"], 0)
        self.assertEqual(inventory["items"], [])

    def test_detects_unverified_models_without_following_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "allowed"
            root.mkdir()
            outside = Path(temp) / "outside"
            outside.mkdir()
            (outside / "secret.pt").write_bytes(b"1" * 2048)
            (root / "ok.PT").write_bytes(b"0" * 2048)
            (root / "empty.pt").touch()
            (root / "other.onnx").write_bytes(b"0" * 2048)
            try:
                (root / "link").symlink_to(outside, target_is_directory=True)
                (root / "bad.pt").symlink_to(outside / "secret.pt")
            except OSError as error:
                if getattr(error, 'winerror', None) == 1314:
                    self.skipTest('Windows account lacks symbolic-link privilege (WinError 1314); run this safety contract on Linux or a symlink-enabled Windows account')
                raise

            report = scan_mother_models([root])
            self.assertEqual(report["status"], "COMPLETED")
            self.assertEqual(len(report["items"]), 1)
            self.assertEqual(report["items"][0]["name"], "ok.PT")
            self.assertEqual(report["items"][0]["status"], "DISCOVERED_UNVERIFIED")
            self.assertFalse(report["items"][0]["trainable"])

    def test_limits_depth_and_file_count(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            deep = root / "a" / "b"
            deep.mkdir(parents=True)
            (deep / "hidden.pt").write_bytes(b"m" * 2048)
            for index in range(3):
                (root / f"{index}.pt").write_bytes(b"x" * 2048)
            shallow = scan_mother_models([root], max_depth=1)
            self.assertFalse(any(row["name"] == "hidden.pt" for row in shallow["items"]))
            limited = scan_mother_models([root], max_models=2)
            self.assertEqual(len(limited["items"]), 2)
            self.assertTrue(limited["truncated"])

    def test_background_inventory_without_roots_is_nonblocking(self):
        inventory = AgentMotherModelInventory([])
        self.assertEqual(inventory.snapshot()["status"], "NOT_CONFIGURED")

    def test_projection_preserves_offline_status_but_never_trains(self):
        report = {"status": "COMPLETED", "items": [{"name": "a.pt", "path": "/models/a.pt",
                      "size_bytes": 3000, "trainable": True, "status": "VERIFIED"}]}
        nodes = [
            {"connection_mode": "local", "node_id": "controller", "runtime": {"mother_model_inventory": report}},
            {"connection_mode": "agent", "node_id": "gpu1", "online": True,
             "display_name": "GPU node", "runtime": {"mother_model_inventory": report}},
            {"connection_mode": "agent", "node_id": "gpu2", "online": False,
             "runtime": {"mother_model_inventory": report}},
        ]
        projected = project_node_inventory(nodes)
        self.assertEqual(len(projected), 2)
        self.assertEqual(projected[0]["status"], "COMPLETED")
        self.assertEqual(projected[0]["items"][0]["status"], "DISCOVERED_UNVERIFIED")
        self.assertFalse(projected[0]["items"][0]["trainable"])
        self.assertEqual(projected[1]["status"], "OFFLINE")


if __name__ == "__main__":
    unittest.main()

def test_scan_reports_independent_missing_permission_and_io_without_losing_findings(tmp_path, monkeypatch):
    good = tmp_path / "configured"
    denied = tmp_path / "denied"
    faulty = tmp_path / "faulty"
    for root in (good, denied, faulty):
        root.mkdir()
    (good / "local.pt").write_bytes(b"synthetic-checkpoint" * 100)
    original_scandir = _MODULE.os.scandir

    def scan(path):
        if path == denied:
            raise PermissionError("isolated fixture")
        if path == faulty:
            raise OSError("isolated fixture")
        return original_scandir(path)

    monkeypatch.setattr(_MODULE.os, "scandir", scan)
    report = scan_mother_models([tmp_path / "missing", denied, faulty, good])
    assert report["status"] == "PARTIAL"
    assert report["permission_errors"] == 1 and report["io_errors"] == 1
    assert {row["code"] for row in report["diagnostics"]} == {"DIRECTORY_MISSING", "PERMISSION_DENIED", "IO_ERROR"}
    assert [row["name"] for row in report["items"]] == ["local.pt"]
    assert report["items"][0]["trainable"] is False
    projection = project_node_inventory([{
        "connection_mode": "agent", "node_id": "fixture-agent", "online": True,
        "runtime": {"mother_model_inventory": report},
    }])[0]
    assert projection["scan_source"] == "agent"
    assert projection["status"] == "PARTIAL"
    assert projection["status_message"] == "扫描部分完成"
    assert [{"code": row["code"], "path": row["path"]} for row in projection["diagnostics"]] == report["diagnostics"]
    assert all(row["message"] for row in projection["diagnostics"])


def test_model_scan_limit_is_observable(tmp_path):
    for name in ("candidate-a.pt", "candidate-b.pt"):
        (tmp_path / name).write_bytes(b"x" * 2048)
    report = scan_mother_models([tmp_path], max_models=1)
    assert report["status"] == "PARTIAL"
    assert report["truncated"]
    assert any(row["code"] == "SCAN_LIMIT_REACHED" for row in report["diagnostics"])


def test_detector_deduplicates_hardlinks_without_skipping_distinct_files(tmp_path):
    original = tmp_path / "original.pt"
    original.write_bytes(b"x" * 2048)
    os.link(original, tmp_path / "alias.pt")
    (tmp_path / "unrelated.pt").write_bytes(b"x" * 2048)
    report = scan_mother_models([tmp_path])
    names = {row["name"] for row in report["items"]}
    assert names & {"original.pt", "alias.pt"}
    assert "unrelated.pt" in names
    assert len(names) == 2


def test_immediate_timeout_and_machine_root_have_distinct_causes(tmp_path):
    report = scan_mother_models([tmp_path], max_seconds=0)
    assert report["status"] == "FAILED"
    assert [row["code"] for row in report["diagnostics"]] == ["SCAN_TIMEOUT"]
    assert report["scanned_dirs"] == 0
    report = scan_mother_models([Path(tmp_path.anchor)])
    assert [row["code"] for row in report["diagnostics"]] == ["DIRECTORY_UNSAFE"]
    assert report["scanned_dirs"] == 0
