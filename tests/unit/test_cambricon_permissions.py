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
                elif flag == "-b":
                    base = {key: entries[key] for key in ("user::", "group::", "other::")}
                    entries.clear()
                    entries.update(base)
                    index += 1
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


def test_v1_directory_read_grant_refuses_masking_in_existing_named_user_rights(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    v1 = anchor.parent.resolve()
    # Pre-existing named user has r but mask=-x, so it is intentionally
    # masked off. Extending the mask to r-x for Runner would unmask it.
    fake.store[str(v1)] = {"user::": 7, "group::": 5, "user:3000": 4, "mask::": 1,
                           "other::": 0}
    before = dict(fake.store[str(v1)])
    with pytest.raises(cc.CambriconContainerError) as refused:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=1,
                                  anchor_path=anchor)
    assert refused.value.reason_code == "MAGICMIND_PERMISSION_READBACK_FAILED"
    # The failed grant never widens the pre-existing masked entry; exclusive
    # entries created earlier in this call are rolled back.
    assert fake.store[str(v1)] == before
    assert "group:2002" not in fake.entries(v1)
    assert "group:2002" not in fake.entries(job_file.resolve())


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
    # Runner can list attempt names inside this task's v1 (r-x), while other
    # ancestors/execution-inputs remain traverse-only (--x).
    v1_dir = (anchor.parent.resolve())
    assert fake.store[str(v1_dir)]["group:2002"] == 5
    assert fake.store[str((v1_dir.parent))]["group:2002"] == 1
    assert fake.store[str((v1_dir.parent.parent))]["group:2002"] == 1
    # Public root is not modified by the runtime (still admin-managed).
    assert fake.store[str(work_root.resolve())]["group:2002"] == 1
    cp.revoke_attempt_access(profile, exclusive=receipt["exclusive"], work_dir=work)
    assert "group:2002" not in fake.store[str(job_file.resolve())]
    assert "group:2002" not in fake.store[str(anchor.resolve())]
    assert "group:2002" not in fake.store[str(v1_dir)]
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


def test_partial_authorization_failure_rolls_back_exclusive_grants_and_keeps_existing_acl(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    # Pre-existing unrelated named ACLs must survive a failed preparation.
    fake.store[str(job_file.resolve())] = {
        "user::": 6, "group::": 4, "group:2999": 1, "user:3000": 4,
        "mask::": 5, "other::": 0,
    }
    fake.store[str(work.resolve())] = {
        "user::": 7, "group::": 5, "group:2002": 1, "mask::": 5, "other::": 0,
    }
    real_run = fake.run

    def failing_run(command, **kwargs):
        if command[0] == "setfacl" and command[-1] == str(anchor.resolve()):
            return SimpleNamespace(returncode=1, stdout="",
                                   stderr="Operation not supported on anchor")
        return real_run(command, **kwargs)

    monkeypatch.setattr(cp.subprocess, "run", failing_run)
    with pytest.raises(cc.CambriconContainerError) as failed:
        cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                  job_id="job12345", task_id="job12345", attempt=1,
                                  anchor_path=anchor)
    assert failed.value.reason_code in {"MAGICMIND_ACL_UNSUPPORTED",
                                        "MAGICMIND_PERMISSION_PREPARATION_FAILED"}
    # Exclusive entries created earlier in this failed call are back to before.
    assert fake.store[str(job_file.resolve())] == {
        "user::": 6, "group::": 4, "group:2999": 1, "user:3000": 4,
        "mask::": 5, "other::": 0,
    }
    assert fake.store[str(work.resolve())] == {
        "user::": 7, "group::": 5, "group:2002": 1, "mask::": 5, "other::": 0,
    }
    assert "group:2002" not in fake.entries(anchor)
    assert "group:2002" not in fake.entries(job_dir.resolve())
    # Shared ancestors stay minimal traverse for sibling tasks.
    assert fake.store[str((work_root / "projects").resolve())]["group:2002"] == 1


def test_revoke_restores_preexisting_named_group_entry_instead_of_deleting_it(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    # A pre-existing caller-group ACL with only traverse on job.json is extended
    # to read for this attempt; cleanup must restore --x, not delete it.
    fake.store[str(job_file.resolve())] = {
        "user::": 6, "group::": 4, "group:2002": 1, "mask::": 5,
        "user:3000": 4, "other::": 0,
    }
    receipt = cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                        job_id="job12345", task_id="job12345", attempt=1,
                                        anchor_path=anchor)
    assert fake.store[str(job_file.resolve())]["group:2002"] == 5  # r-x
    cp.revoke_attempt_access(profile, exclusive=receipt["exclusive"],
                             attempt=1, anchor_dir=receipt["anchor_dir"], work_dir=work)
    restored = fake.store[str(job_file.resolve())]
    assert restored["group:2002"] == 1 and restored["user:3000"] == 4


def test_same_job_old_attempt_cleanup_preserves_job_grants_for_new_attempt(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor1 = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    receipt1 = cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                         job_id="job12345", task_id="job12345", attempt=1,
                                         anchor_path=anchor1)
    anchor2 = anchor1.with_name("attempt-2.json")
    anchor2_data = json.loads(anchor1.read_text(encoding="utf-8"))
    anchor2_data["attempt"] = 2
    anchor2.write_text(json.dumps(anchor2_data), encoding="utf-8")
    receipt2 = cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                         job_id="job12345", task_id="job12345", attempt=2,
                                         anchor_path=anchor2)
    cp.revoke_attempt_access(profile, exclusive=receipt1["exclusive"],
                             attempt=1, anchor_dir=receipt1["anchor_dir"], work_dir=work)
    # Job-wide entries stay for the new attempt; only attempt-1's own anchor
    # file is revoked; attempt-2's anchor remains readable.
    assert fake.store[str(job_file.resolve())]["group:2002"] == 4
    assert fake.store[str(work.resolve())]["group:2002"] == 1
    assert "group:2002" not in fake.entries(anchor1)
    assert fake.store[str(anchor2.resolve())]["group:2002"] == 4
    # The new attempt can still enumerate v1 after the old attempt cleanup.
    assert fake.store[str(anchor2.parent.resolve())]["group:2002"] == 5
    cp.revoke_attempt_access(profile, exclusive=receipt2["exclusive"],
                             attempt=2, anchor_dir=receipt2["anchor_dir"], work_dir=work)
    assert "group:2002" not in fake.entries(job_file.resolve())
    assert "group:2002" not in fake.entries(anchor2.resolve())
    assert "group:2002" not in fake.entries(anchor2.parent.resolve())


def test_request_directory_cleanup_uses_recorded_request_identity_only(tmp_path, monkeypatch):
    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor = _prepare_tree(tmp_path)
    owner_uid = work.stat().st_uid
    profile = _profile(tmp_path, work_root=work_root)
    profile["container_user"] = f"{owner_uid}:2002"
    runner_root = work / ".magicmind-runner"
    runner_root.mkdir()
    id_one = "mm_" + "1" * 32
    id_two = "mm_" + "2" * 32
    id_foreign = "mm_" + "3" * 32
    for request_id, name in ((id_one, "mlu370-s4-fp16.magicmind"),
                             (id_two, "mlu370-s4-fp16.magicmind"),
                             (id_foreign, "mlu370-s4-fp16.magicmind")):
        child = runner_root / request_id
        child.mkdir()
        (child / name).write_bytes(b"x")
    # A directory with unexpected content must never be removed recursively.
    id_odd = "mm_" + "4" * 32
    (runner_root / id_odd).mkdir()
    (runner_root / id_odd / "other.bin").write_bytes(b"y")
    cp.record_attempt_request(work, 1, id_one)
    cp.record_attempt_request(work, 1, id_odd)
    cp.record_attempt_request(work, 2, id_two)
    result = cp.cleanup_attempt_request_dirs(work, profile, 1)
    assert result["removed"] == [id_one]
    assert not (runner_root / id_one).exists()
    assert (runner_root / id_two).is_dir()
    assert (runner_root / id_foreign).is_dir()
    assert (runner_root / id_odd).is_dir()
    assert any(row["request_id"] == id_odd and row["reason"] == "unexpected_content"
               for row in result["retained"])
    assert not (work / ".magicmind-attempt-1-requests.json").exists()
    assert (work / ".magicmind-attempt-2-requests.json").is_file()
    # No state file for this attempt: nothing is globbed or removed.
    assert cp.cleanup_attempt_request_dirs(work, profile, 9)["status"] == "NO_STATE"
    assert (runner_root / id_two).is_dir()


def test_old_attempt_check_then_new_attempt_prepare_is_serialized_before_old_revoke(tmp_path, monkeypatch):
    import threading

    fake = FakeAcl()
    fake.install(monkeypatch, tmp_path)
    work_root, job_dir, work, job_file, anchor1 = _prepare_tree(tmp_path)
    _seed_public_root(fake, work_root)
    profile = _profile(tmp_path, work_root=work_root)
    receipt1 = cp.prepare_attempt_access(profile, work_root=work_root, project_id="p1",
                                         job_id="job12345", task_id="job12345", attempt=1,
                                         anchor_path=anchor1)
    real_higher = cp._higher_attempt_exists
    checked = threading.Event()
    release_old = threading.Event()
    calls = []

    def hooked(anchor_dir, attempt):
        result = real_higher(anchor_dir, attempt)  # old attempt checked: no newer attempt yet
        calls.append(("check", attempt, result))
        checked.set()
        release_old.wait(timeout=5)
        return result

    monkeypatch.setattr(cp, "_higher_attempt_exists", hooked)
    old_result = {}

    def run_old_revoke():
        old_result["value"] = cp.revoke_attempt_access(
            profile, exclusive=receipt1["exclusive"], attempt=1,
            anchor_dir=receipt1["anchor_dir"], work_dir=work)

    old_thread = threading.Thread(target=run_old_revoke)
    old_thread.start()
    assert checked.wait(timeout=5)
    # New attempt starts preparing AFTER the old attempt's check, while the old
    # attempt still holds the job-scoped lock and has not revoked yet.
    anchor2 = anchor1.with_name("attempt-2.json")
    anchor_data = json.loads(anchor1.read_text(encoding="utf-8"))
    anchor_data["attempt"] = 2
    anchor2.write_text(json.dumps(anchor_data), encoding="utf-8")
    new_result = {}

    def run_new_prepare():
        try:
            new_result["value"] = cp.prepare_attempt_access(
                profile, work_root=work_root, project_id="p1", job_id="job12345",
                task_id="job12345", attempt=2, anchor_path=anchor2)
        except Exception as error:  # stored to surface thread failures in the assertion below
            new_result["error"] = f"{type(error).__name__}: {error}"

    new_thread = threading.Thread(target=run_new_prepare)
    new_thread.start()
    new_thread.join(timeout=0.3)
    assert new_thread.is_alive(), (
        "new attempt preparation must wait for old attempt revocation lock: "
        f"{new_result}")
    release_old.set()
    old_thread.join(timeout=5)
    new_thread.join(timeout=5)
    assert not old_thread.is_alive() and not new_thread.is_alive()
    assert old_result["value"]["newer_attempt_present"] is False
    assert new_result["value"]["status"] == "PREPARED"
    # Old revoke completed first, then new prepare re-established every ACL
    # the new attempt needs; the new attempt is complete and revocable.
    assert fake.store[str(job_file.resolve())]["group:2002"] == 4
    assert fake.store[str(work.resolve())]["group:2002"] == 1
    assert fake.store[str(anchor2.resolve())]["group:2002"] == 4
    cp.revoke_attempt_access(profile, exclusive=new_result["value"]["exclusive"],
                             attempt=2, anchor_dir=new_result["value"]["anchor_dir"],
                             work_dir=work)
    assert "group:2002" not in fake.entries(job_file.resolve())
    assert "group:2002" not in fake.entries(anchor2.resolve())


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
