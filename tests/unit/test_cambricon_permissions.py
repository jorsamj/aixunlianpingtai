import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core import cambricon_container as cc
from platform_core import cambricon_permissions as cp


def _profile(tmp_path, *, work_root=None):
    return {
        "schema": cc.PROFILE_SCHEMA, "id": "mlu370-fixed", "image": "r/m:1",
        "image_digest": "sha256:" + "a" * 64, "container_python": "/opt/mind/bin/python",
        "python_version": "3.10.0", "sdk_version": "1.14.2", "board": "mlu370-s4",
        "arch": "mtp_372", "precision": "fp16",
        "runner_socket": str(tmp_path / "run" / "runner.sock"),
        "entry_script": str(tmp_path / "entry.py"),
        "work_root": str(work_root or (tmp_path / "data")),
        "container_user": "2001:2002", "runner_socket_gid": 2002,
        "docker_socket_gid": 2003,
        "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64, "disk_mb": 1024},
        "device_policy": {"mode": "none"},
        "docker_binary": "/usr/bin/true", "docker_socket": str(tmp_path / "run" / "docker.sock"),
    }


def _base_entries():
    return {"user::": 7, "group::": 5, "other::": 0}


class FakeAcl:
    """In-memory POSIX ACL model used to prove Worker-side ACL decisions on any OS."""

    def __init__(self):
        self.store = {}
        self.commands = []

    def entries(self, path: Path) -> dict:
        return self.store.setdefault(str(Path(path)), _base_entries())

    def read(self, path, *, getfacl):
        return dict(self.entries(path))

    def run(self, command, **kwargs):
        self.commands.append(list(command))
        setfacl = command[0]
        if self.tool == setfacl:
            path = command[-1]
            entries = self.entries(path)
            index = 1
            while index < len(command) - 1:
                flag = command[index]
                if flag == "-m":
                    spec = command[index + 1]
                    if spec.startswith("mask::"):
                        entries["mask::"] = cp._bits(spec.split("::", 1)[1])
                    else:
                        kind, gid, perm = spec.split(":")
                        entries[f"{kind}:{gid}"] = cp._bits(perm)
                    index += 2
                elif flag == "-x":
                    entries.pop(command[index + 1], None)
                    index += 2
                else:
                    raise AssertionError(f"unsupported fake setfacl command: {command}")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if self.tool == getfacl:
            lines = [f"{key.replace('::', '::')}:{cp._perm(value)}"
                     for key, value in sorted(self.entries(command[-1]).items())]
            return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")
        raise AssertionError(f"unsupported fake acl binary: {command}")

    def install(self, monkeypatch, tmp_path):
        self.tool = "setfacl"
        monkeypatch.setattr(cp, "_is_posix", lambda: True)
        monkeypatch.setattr(cp, "_acl_tools", lambda: ("setfacl", "getfacl"))
        monkeypatch.setattr(cp, "_read_acl", self.read)
        monkeypatch.setattr(cp.subprocess, "run", self.run)


def test_effective_bits_follows_posix_acl_mask():
    entries = {"user::": 7, "group::": 5, "group:2002": 1, "mask::": 5, "other::": 0}
    assert cp.effective_bits(entries, uid=1000, gid=1000, owner_uid=1000, owner_gid=1000) == 7
    assert cp.effective_bits(entries, uid=2001, gid=2002, owner_uid=1000, owner_gid=1000) == 1
    masked = {"user::": 7, "group::": 5, "group:2002": 7, "mask::": 1, "other::": 0}
    assert cp.effective_bits(masked, uid=2001, gid=2002, owner_uid=1000, owner_gid=1000) == 1
    assert cp.effective_bits({"user::": 7, "group::": 5, "other::": 0},
                             uid=9999, gid=9999, owner_uid=1000, owner_gid=1000) == 0


def test_grant_and_revoke_named_group_is_minimal_idempotent_and_preserves_acl(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    target = tmp_path / "dir"
    target.mkdir()
    grant = cp.grant_named_group(target, 2002, 1, role="traverse")
    assert grant["status"] == "GRANTED" and grant["changed"] is True
    entries = fake.entries(target)
    assert entries["group:2002"] == 1
    assert entries["group::"] == 5 and entries["mask::"] == 5  # owning group unchanged
    assert entries["user::"] == 7 and entries["other::"] == 0
    assert cp.grant_named_group(target, 2002, 1, role="traverse")["status"] == "ALREADY_PRESENT"
    revoked = cp.revoke_named_group(target, 2002, granted_bits=1, role="traverse")
    assert revoked["status"] == "REVOKED"
    assert "group:2002" not in fake.entries(target)

    # A named entry that already carries x but is masked off must not be
    # silently unmasked when adding traverse for the runner group.
    fake.store[str(target)] = {"user::": 7, "group:2002": 1, "group:2999": 1,
                               "mask::": 0, "other::": 0}
    with pytest.raises(cc.CambriconContainerError) as refused:
        cp.grant_named_group(target, 2002, 1, role="traverse")
    assert refused.value.reason_code == "MAGICMIND_PERMISSION_READBACK_FAILED"


def test_revoke_keeps_entries_with_extra_bits_from_other_owners(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    target = tmp_path / "file"
    target.write_text("x", encoding="utf-8")
    fake.store[str(target)] = {"user::": 6, "group::": 4, "group:2002": 7, "mask::": 7, "other::": 0}
    result = cp.revoke_named_group(target, 2002, granted_bits=4, role="read")
    assert result["status"] == "RETAINED_EXTRA_BITS"
    assert fake.entries(target)["group:2002"] == 7


def _prepare_tree(tmp_path):
    work_root = tmp_path / "data"
    project = work_root / "projects" / "p1" / "deployment"
    job_dir = project / "jobs" / "job12345"
    work = job_dir / "work"
    work.mkdir(parents=True)
    work_root.chmod(0o750)
    job_file = job_dir / "job.json"
    job_file.write_text(json.dumps({"id": "job12345", "project_id": "p1", "task_id": "job12345",
                                    "target": "cambricon", "status": "running"}), encoding="utf-8")
    artifacts = work_root / "task_runtime" / "artifacts" / "job12345" / "execution-inputs" / "v1"
    artifacts.mkdir(parents=True)
    anchor = artifacts / "attempt-1.json"
    anchor.write_text(json.dumps({
        "schema": cc.EXECUTION_AUTHORIZATION_SCHEMA, "task_id": "job12345",
        "project_id": "p1", "job_id": "job12345", "attempt": 1,
        "target": "cambricon", "task_kind": "MODEL_CONVERSION",
    }), encoding="utf-8")
    return work_root, job_dir, work, job_file, anchor


def _seed_public_root(fake, work_root):
    fake.store[str(work_root.resolve())] = {
        "user::": 7, "group::": 5, "group:2002": 1, "mask::": 5, "other::": 0}


def test_prepare_attempt_access_grants_minimal_acl_and_tracks_exclusive(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    receipt = cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                        job_id="job12345", task_id="job12345", attempt=1,
                                        anchor_path=anchor)
    assert receipt["status"] == "PREPARED"
    assert receipt["public_root"]["status"] == "TRAVERSABLE"
    # Shared ancestors get traverse only (x=1) and are not in the exclusive list.
    shared = fake.store[str((work_root / "projects").resolve())]
    assert shared["group:2002"] == 1
    exclusive_paths = {item["path"] for item in receipt["exclusive"]}
    assert str(work.resolve()) in exclusive_paths
    assert str(job_file.resolve()) in exclusive_paths
    assert str(anchor.resolve()) in exclusive_paths
    assert fake.store[str(job_file.resolve())]["group:2002"] == 4
    assert fake.store[str(anchor.resolve())]["group:2002"] == 4
    # Public root is not modified by the runtime (still admin-managed).
    assert fake.store[str(work_root.resolve())]["group:2002"] == 1
    cp.revoke_attempt_access(profile, exclusive=receipt["exclusive"], work_dir=work)
    assert "group:2002" not in fake.store[str(job_file.resolve())]
    assert "group:2002" not in fake.store[str(anchor.resolve())]
    assert fake.store[str((work_root / "projects").resolve())]["group:2002"] == 1


def test_prepare_attempt_access_rejects_terminal_expired_symlink_and_unprepared_root(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    profile = _profile(tmp_path, work_root=work_root)
    # Missing admin public-root traverse fails closed with an explicit admin action.
    with pytest.raises(cc.CambriconContainerError) as unprepared:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=1,
                                  anchor_path=anchor)
    assert unprepared.value.reason_code == "MAGICMIND_PUBLIC_ROOT_NOT_PREPARED"
    _seed_public_root(fake, work_root)
    # Expired/mismatched attempt identity in anchor is refused.
    with pytest.raises(cc.CambriconContainerError) as expired:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=2,
                                  anchor_path=anchor)
    assert expired.value.reason_code == "MAGICMIND_TASK_AUTHORIZATION_REJECTED"
    # Terminal job record never regains execution authorization.
    job = json.loads(job_file.read_text(encoding="utf-8"))
    job["status"] = "done"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    with pytest.raises(cc.CambriconContainerError) as terminal:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=1,
                                  anchor_path=anchor)
    assert terminal.value.reason_code == "MAGICMIND_TASK_AUTHORIZATION_REJECTED"
    job["status"] = "running"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    # Out-of-root anchor is refused.
    outside = tmp_path / "outside.json"
    outside.write_text(anchor.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(cc.CambriconContainerError) as escaped:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=1,
                                  anchor_path=outside)
    assert escaped.value.reason_code == "MAGICMIND_PATH_REJECTED"


def test_prepare_input_access_exposes_only_regular_onnx_in_work_dir(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    onnx = work / "magicmind-input.onnx"
    onnx.write_bytes(b"onnx")
    result = cp.prepare_input_access(profile, work_dir=work, input_path=onnx)
    assert result["status"] == "PREPARED"
    assert fake.store[str(onnx.resolve())]["group:2002"] == 4
    assert fake.store[str(onnx.resolve())]["group::"] == 5
    outside = tmp_path / "outside.onnx"
    outside.write_bytes(b"onnx")
    with pytest.raises(cc.CambriconContainerError) as rejected:
        cp.prepare_input_access(profile, work_dir=work, input_path=outside)
    assert rejected.value.reason_code == "MAGICMIND_PATH_REJECTED"


def test_job_record_permission_hook_skips_terminal_other_targets_and_outside_paths(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    profile = _profile(tmp_path, work_root=work_root)
    monkeypatch.setattr(cp, "container_profile_configured", lambda: profile)
    temp = job_dir / ".job.json.1.tmp"
    temp.write_text("{}", encoding="utf-8")
    payload = {"id": "job12345", "project_id": "p1", "target": "cambricon", "status": "running"}
    assert cp.apply_job_record_permissions(temp, payload, target=job_file)["status"] == "GRANTED"
    assert fake.store[str(temp)]["group:2002"] == 4
    terminal = {**payload, "status": "done"}
    assert cp.apply_job_record_permissions(temp, terminal, target=job_file) is None
    other = {**payload, "target": "sophon"}
    assert cp.apply_job_record_permissions(temp, other, target=job_file) is None
    outside = tmp_path / "job.json"
    outside.write_text("{}", encoding="utf-8")
    assert cp.apply_job_record_permissions(outside, payload, target=outside) is None
