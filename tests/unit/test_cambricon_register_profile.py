import json
from pathlib import Path

from tools import cambricon_register_profile as tool


def _profile(tmp_path):
    root = tmp_path
    return {
        "schema": "magicmind-container-profile-v1",
        "id": "magicmind-mlu370-s4-fp16-v1",
        "image": "registry.invalid/magicmind:1.14.2",
        "image_digest": "sha256:" + "a" * 64,
        "container_python": "/opt/magicmind/bin/python",
        "python_version": "3.10.0",
        "sdk_version": "1.14.2",
        "board": "mlu370-s4",
        "arch": "mtp_372",
        "precision": "fp16",
        "runner_socket": str(root / "runner.sock"),
        "entry_script": str(root / "entry.py"),
        "work_root": str(root / "data"),
        "container_user": "1001:1002",
        "limits": {"timeout_seconds": 600, "cpu": 2, "memory_mb": 4096,
                   "pids": 256, "disk_mb": 4096},
        "device_policy": {"mode": "none"},
        "docker_binary": str(root / "docker"),
        "docker_socket": str(root / "docker.sock"),
        "runner_socket_gid": 1002,
        "docker_socket_gid": 1003,
    }


def test_registration_default_check_is_read_only_and_apply_is_idempotent(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(_profile(tmp_path)), encoding="utf-8")
    target = tmp_path / "admin" / "profile.json"
    plan = tool.plan_registration(source, target)
    assert plan["action"] == "create" and plan["writes_performed"] is False
    assert not target.exists()

    applied = tool.apply_registration(plan)
    assert applied["action"] == "created" and applied["writes_performed"] is True
    assert applied["requires_reprobe_after_change"] is True
    assert target.is_file()
    first = target.read_bytes()

    again = tool.plan_registration(source, target)
    assert again["action"] == "unchanged"
    reapplied = tool.apply_registration(again)
    assert reapplied["writes_performed"] is False
    assert target.read_bytes() == first

    # A conflicting existing profile is never overwritten.
    changed = _profile(tmp_path)
    changed["limits"]["timeout_seconds"] = 900
    source.write_text(json.dumps(changed), encoding="utf-8")
    conflict = tool.plan_registration(source, target)
    assert conflict["action"] == "conflict" and conflict["exit_code"] == 2
    assert tool.apply_registration(conflict)["writes_performed"] is False
    assert target.read_bytes() == first


def test_registration_rejects_invalid_or_relative_target(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"schema": "wrong"}), encoding="utf-8")
    assert tool.main(["--source-profile", str(source),
                      "--target-profile", str(tmp_path / "profile.json")]) == 1
    source.write_text(json.dumps(_profile(tmp_path)), encoding="utf-8")
    assert tool.main(["--source-profile", str(source),
                      "--target-profile", "relative/profile.json"]) == 1
    assert not (Path.cwd() / "relative" / "profile.json").exists()
