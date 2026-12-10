"""Bound an SDK stage while retaining the Worker-owned Linux process group."""

import os
import secrets
import subprocess
import tempfile
import time

import psutil


class StageProcessLeak(RuntimeError):
    """A stage left child processes after its leader exited."""


class StageCleanupUnverified(RuntimeError):
    """The stage cannot prove its processes stopped writing."""


class StageTimeout(subprocess.TimeoutExpired):
    """The stage deadline expired and its process scope was drained."""


def _stage_members(group, token):
    expected = b"DSH_SOPHON_STAGE=" + token.encode("ascii")
    for process in psutil.process_iter():
        try:
            if os.getpgid(process.pid) != group or process.status() == psutil.STATUS_ZOMBIE:
                continue
            with open(f"/proc/{process.pid}/environ", "rb") as stream:
                if expected in stream.read().split(b"\0"):
                    yield process
        except (ProcessLookupError, FileNotFoundError, psutil.NoSuchProcess):
            continue
        except (PermissionError, psutil.AccessDenied) as error:
            raise StageCleanupUnverified("无法核验 SDK 阶段进程归属") from error


def _drain_scope(process, group, token):
    had_members = False
    deadline = time.monotonic() + 5
    while True:
        process.poll()
        members = list(_stage_members(group, token))
        if not members and process.returncode is not None:
            return had_members
        had_members |= bool(members)
        for member in members:
            try:
                member.kill()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied as error:
                raise StageCleanupUnverified("无法终止 SDK 阶段进程") from error
        if time.monotonic() >= deadline:
            raise StageCleanupUnverified("SDK 阶段进程退出尚未核验")
        time.sleep(0.05)


def run_stage(command, *, cwd, env, timeout, on_line):
    """Stream complete lines and verify cleanup, including a leaderless stage."""
    token = secrets.token_hex(24)
    child_env = dict(os.environ if env is None else env)
    # Preserve the task runtime group token for cancellation/recovery. A
    # separate stage token lets this worker terminate only this SDK invocation.
    child_env["DSH_SOPHON_STAGE"] = token
    if os.environ.get("DSH_PROCESS_GROUP_TOKEN"):
        child_env["DSH_PROCESS_GROUP_TOKEN"] = os.environ["DSH_PROCESS_GROUP_TOKEN"]
    group = os.getpgrp()
    deadline = time.monotonic() + timeout if timeout is not None else None
    output = bytearray()
    pending = b""
    with tempfile.TemporaryDirectory(prefix="sophon-stage-") as temp:
        log_path = os.path.join(temp, "output.log")
        with open(log_path, "wb") as sink, open(log_path, "rb") as reader:
            process = subprocess.Popen(command, cwd=cwd, env=child_env, stdout=sink, stderr=subprocess.STDOUT)

            def consume(final=False):
                nonlocal pending
                chunk = reader.read()
                output.extend(chunk)
                lines = (pending + chunk).split(b"\n")
                pending = lines.pop()
                for line in lines:
                    on_line(line.rstrip(b"\r").decode("utf-8", "replace"))
                if final and pending:
                    on_line(pending.decode("utf-8", "replace"))

            expired = False
            try:
                while process.poll() is None:
                    consume()
                    if deadline is not None and time.monotonic() >= deadline:
                        expired = True
                        break
                    time.sleep(0.1)
            finally:
                try:
                    leaked = _drain_scope(process, group, token)
                finally:
                    consume(final=True)
            if expired:
                raise StageTimeout(command, timeout, output=bytes(output))
            if leaked:
                raise StageProcessLeak("SDK 阶段进程退出后仍有子进程，已清理并拒绝认定该阶段通过")
            return subprocess.CompletedProcess(command, process.returncode, output.decode("utf-8", "replace"))
